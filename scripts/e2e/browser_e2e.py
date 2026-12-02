#!/usr/bin/env python3
"""Browser E2E for the deployed UI, driven through a real browser with Playwright.

Intended to run on the Windows PC with the installed Microsoft Edge, against the
Session Manager tunnel -- the same path a user takes:

    Edge (Windows) -> http://localhost:7860 -> SSM tunnel -> instance 127.0.0.1:7860 -> container (GPU)

It uploads files through the page's file inputs, clicks the buttons, moves the
confidence slider with the mouse, downloads the exports through the browser
context, and records screenshots, timings and checks.

    python browser_e2e.py --inputs DIR --out DIR [--url http://localhost:7860] [--headed]

DIR comes from scripts/e2e/make_inputs.py (still_*.jpg, clip_*.mp4, perf_*.mp4).
Writes OUT/results.json, OUT/screenshots/*.png and OUT/downloads/<step>/*.
Exit code 0 only if every check passed. Needs only `pip install playwright`;
with --channel msedge (default) no browser download is needed on Windows.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import sys
import time
import traceback
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

from playwright.sync_api import Page, expect, sync_playwright
from playwright.sync_api import TimeoutError as PWTimeout

#: Element ids this script relies on (app/ui.py defines them; a unit test keeps them in sync).
ELEMENT_IDS = (
    "run-info", "tab-compare", "tab-single", "tab-settings",
    "real-file", "gen-file", "run-btn", "score-slider", "iou-slider", "single-target-mode",
    "status-md", "alignment-md", "summary-md", "status-plot", "timeseries-plot",
    "comparison-image", "frames-table", "want-video", "export-btn", "export-md",
    "export-files", "export-video",
    "single-file", "single-score", "single-video-cb", "single-btn", "single-md",
    "single-image", "single-video", "single-table", "single-files",
    "scheduled-stop",  # only rendered on a host with auto-stop (checked with --expect-stop-at)
)

LONG = 45 * 60 * 1000   # ms; a 20 s 1080p pair plus rendering stays well inside this


class Run:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.shots = out / "screenshots"
        self.dl = out / "downloads"
        self.shots.mkdir(parents=True, exist_ok=True)
        self.dl.mkdir(parents=True, exist_ok=True)
        self.results: dict = {"started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "steps": [], "console_errors": []}
        self.step: dict | None = None

    def begin(self, name: str, title: str) -> dict:
        self.step = {"name": name, "title": title, "checks": [], "timings_s": {}, "files": {}, "notes": {}}
        self.results["steps"].append(self.step)
        print(f"\n=== {name}: {title}", flush=True)
        return self.step

    def check(self, what: str, ok: bool, detail: str = "") -> bool:
        self.step["checks"].append({"check": what, "pass": bool(ok), "detail": detail})
        print(f"  [{'PASS' if ok else 'FAIL'}] {what}" + (f" — {detail}" if detail else ""), flush=True)
        return bool(ok)

    def timing(self, key: str, seconds: float) -> float:
        self.step["timings_s"][key] = round(seconds, 3)
        print(f"  {key}: {seconds:.2f}s", flush=True)
        return seconds

    def shot(self, page: Page, name: str, *, selector: str | None = None) -> str:
        path = self.shots / f"{name}.png"
        if selector:
            page.locator(selector).scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            page.locator(selector).screenshot(path=str(path))
        else:
            reveal_page(page)
            page.screenshot(path=str(path), full_page=True)
        self.step.setdefault("screenshots", []).append(path.name)
        return path.name

    def save(self) -> None:
        self.results["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        self.results["passed"] = sum(c["pass"] for s in self.results["steps"] for c in s["checks"])
        self.results["total"] = sum(len(s["checks"]) for s in self.results["steps"])
        (self.out / "results.json").write_text(json.dumps(self.results, indent=2, ensure_ascii=False), encoding="utf-8")


# ------------------------------------------------------------------ page helpers

def upload(page: Page, elem_id: str, path: Path) -> float:
    """Choose a file in the component's file input; return seconds until the upload POST finished.

    A gr.File that already holds a file shows a preview instead of the file input,
    so clear it first with its clear (x) button, as a user would.
    """
    comp = page.locator(f"#{elem_id}")
    if comp.locator("input[type=file]").count() == 0:
        comp.locator("button.icon-button").first.click()
        comp.locator("input[type=file]").wait_for(state="attached", timeout=30_000)
    t0 = time.perf_counter()
    with page.expect_response(lambda r: r.url.split("?")[0].endswith("/gradio_api/upload")
                              and r.request.method == "POST", timeout=LONG) as info:
        comp.locator("input[type=file]").set_input_files(str(path))
    if not info.value.ok:
        raise RuntimeError(f"upload of {path.name} failed: HTTP {info.value.status}")
    elapsed = time.perf_counter() - t0
    # the preview renders the name as separate stem / extension spans; match the attribute
    expect(comp.locator(f'td.filename[aria-label="{path.name}"]')).to_be_attached(timeout=60_000)
    return elapsed


def text_of(page: Page, elem_id: str) -> str:
    return page.locator(f"#{elem_id}").inner_text()


def reveal_page(page: Page) -> None:
    """Scroll through the page: Gradio renders plots and images only once they enter the viewport."""
    height = page.evaluate("document.body.scrollHeight")
    for y in range(0, height + 1, 700):
        page.evaluate(f"window.scrollTo(0, {y})")
        page.wait_for_timeout(150)
    page.wait_for_timeout(800)
    page.evaluate("window.scrollTo(0, 0)")


def plot_rendered(page: Page, elem_id: str, timeout: int = 30_000) -> bool:
    """True once Plotly has drawn into the component (the empty placeholder has no .main-svg)."""
    page.locator(f"#{elem_id}").scroll_into_view_if_needed()
    try:
        page.locator(f"#{elem_id} .js-plotly-plot .main-svg").first.wait_for(state="visible", timeout=timeout)
        return True
    except PWTimeout:
        return False


def image_loaded(page: Page, elem_id: str, timeout: int = 30_000) -> dict | None:
    """Natural size of the decoded <img> in the component, or None if no picture loaded."""
    page.locator(f"#{elem_id}").scroll_into_view_if_needed()
    try:
        page.wait_for_function(
            "id => { const i = document.querySelector('#' + id + ' img'); return i && i.complete && i.naturalWidth > 0; }",
            arg=elem_id, timeout=timeout)
    except PWTimeout:
        return None
    return page.eval_on_selector(f"#{elem_id} img", "i => ({width: i.naturalWidth, height: i.naturalHeight})")


def run_job(page: Page, action, watch_id: str, timeout: int = LONG) -> float:
    """Trigger an event and wait until Gradio finished updating `watch_id`; return seconds.

    Every output component carries a status tracker that loses its `hide` class
    while the event runs and gets it back when the result is rendered.
    """
    tracker = f"#{watch_id} [data-testid=status-tracker]"
    busy = "sel => { const t = document.querySelector(sel); return !!t && !t.classList.contains('hide'); }"
    idle = "sel => { const t = document.querySelector(sel); return !t || t.classList.contains('hide'); }"
    t0 = time.perf_counter()
    action()
    try:
        page.wait_for_function(busy, arg=tracker, timeout=15_000)
    except PWTimeout:
        pass   # finished before the first poll
    page.wait_for_function(idle, arg=tracker, timeout=timeout)
    return time.perf_counter() - t0


def fetch(page: Page, url: str, dest_dir: Path) -> tuple[Path, int, float]:
    """Download through the browser context (same tunnel, same session cookies)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    resp = page.request.get(url, timeout=LONG)
    body = resp.body()
    elapsed = time.perf_counter() - t0
    if not resp.ok:
        raise RuntimeError(f"GET {url} -> HTTP {resp.status}")
    name = Path(unquote(urlparse(url).path)).name or "download.bin"
    path = dest_dir / name
    path.write_bytes(body)
    return path, len(body), elapsed


def download_files(run: Run, page: Page, elem_id: str, sub: str) -> dict[str, int]:
    hrefs = page.eval_on_selector_all(f"#{elem_id} a[href]", "els => els.map(e => e.href)")
    hrefs = sorted({h for h in hrefs if "file=" in h})
    got, total_bytes, total_s = {}, 0, 0.0
    for href in hrefs:
        path, n, s = fetch(page, href, run.dl / sub)
        got[path.name] = n
        total_bytes += n
        total_s += s
    run.step["files"].update({f"{sub}/{k}": v for k, v in got.items()})
    run.timing(f"download_{elem_id}", total_s)
    run.step["notes"][f"download_{elem_id}_bytes"] = total_bytes
    return got


def video_state(page: Page, elem_id: str, timeout: int = 120_000) -> dict:
    """Wait until the <video> in the component can play; return what the browser decoded."""
    page.wait_for_function(
        "id => { const v = document.querySelector('#' + id + ' video'); return v && v.readyState >= 2; }",
        arg=elem_id, timeout=timeout,
    )
    return page.eval_on_selector(
        f"#{elem_id} video",
        "v => ({src: v.currentSrc, duration: v.duration, width: v.videoWidth, height: v.videoHeight, readyState: v.readyState})",
    )


def open_tab(page: Page, name: str) -> None:
    page.get_by_role("tab", name=name).click()


# ------------------------------------------------------------------ steps

def step_home(run: Run, page: Page, url: str, expect_stop_at: str | None = None) -> None:
    run.begin("home", "Open the app in the browser")
    t0 = time.perf_counter()
    # Not "networkidle": the Gradio page keeps a connection open, so that state never comes.
    page.goto(url, wait_until="domcontentloaded", timeout=180_000)
    expect(page.locator("#run-info")).to_be_visible(timeout=120_000)
    run.timing("page_load", time.perf_counter() - t0)
    info = text_of(page, "run-info")
    run.check("header shows inference device cuda", "cuda" in info, info.strip()[:160])
    if expect_stop_at:
        banner = page.locator("#scheduled-stop")
        shown = banner.count() > 0 and banner.is_visible()
        text = text_of(page, "scheduled-stop") if shown else ""
        run.check(f"header shows the scheduled power-off ({expect_stop_at})",
                  shown and f"powers off automatically at {expect_stop_at}" in text, text.strip()[:160])
    run.results["browser"] = {
        "user_agent": page.evaluate("navigator.userAgent"),
        "platform": page.evaluate("navigator.platform"),
    }
    run.shot(page, "01_home")


def step_single(run: Run, page: Page, inputs: Path, name: str, file: str, *, expect_persons: int | None,
                video: bool, shot: str) -> None:
    run.begin(name, f"Single input: {file}")
    open_tab(page, "Single input")
    run.timing("upload", upload(page, "single-file", inputs / file))
    run.timing("process_click_to_result",
               run_job(page, lambda: page.locator("#single-btn").click(), "single-md"))
    summary = text_of(page, "single-md")
    run.step["notes"]["summary"] = summary
    run.check("summary rendered for this file", "Detection summary" in summary and file in summary)
    size = image_loaded(page, "single-image")
    run.check("annotated frame (BBox + 'person <conf>') displayed", size is not None,
              f"{size['width']}x{size['height']}" if size else "no image")
    table = page.locator("#single-table")
    if not table.is_visible():
        page.get_by_role("button", name="Detections").click()
    expect(table).to_contain_text("person", timeout=30_000)
    text = table.inner_text()
    n_person = len(re.findall(r"\bperson\b", text))
    confs = [float(x) for x in re.findall(r"\bperson\s+(0\.\d+)", text)]
    run.step["notes"]["table_excerpt"] = text[:1500]
    run.check("detections table lists category 'person' with its confidence", n_person > 0 and len(confs) == n_person,
              f"{n_person} row(s), confidences {confs[:5]}")
    if expect_persons is not None:
        run.check(f"{expect_persons} person(s) detected", n_person == expect_persons, f"rows={n_person}")
    if video:
        state = video_state(page, "single-video")
        run.step["notes"]["video"] = state
        run.check("annotated MP4 plays in the browser", state["readyState"] >= 2 and state["width"] > 0,
                  f"{state['width']}x{state['height']}, {state['duration']:.1f}s")
        path, n, s = fetch(page, state["src"], run.dl / name)
        run.step["files"][f"{name}/{path.name}"] = n
        run.timing("download_video", s)
    download_files(run, page, "single-files", name)
    run.shot(page, shot)
    run.shot(page, f"{shot}_frame", selector="#single-image")


def step_compare(run: Run, page: Page, inputs: Path, name: str, real: str, gen: str, *, shot: str,
                 expect_geometry: bool = True) -> str:
    run.begin(name, f"Compare: {real} vs {gen}")
    open_tab(page, "Real vs generated")
    run.timing("upload_real", upload(page, "real-file", inputs / real))
    run.timing("upload_gen", upload(page, "gen-file", inputs / gen))
    run.timing("process_click_to_result",
               run_job(page, lambda: page.locator("#run-btn").click(), "summary-md"))
    expect(page.locator("#summary-md")).to_contain_text("Agreement summary", timeout=60_000)
    summary = text_of(page, "summary-md")
    run.step["notes"]["status"] = text_of(page, "status-md")
    run.step["notes"]["alignment"] = text_of(page, "alignment-md")
    run.step["notes"]["summary"] = summary
    run.check("Detection retention rate shown", "Detection retention rate" in summary)
    run.check("no miss / false-detection wording", "miss rate" not in summary.lower()
              and "false detection rate" not in summary.lower())
    if real.endswith(".mp4"):   # timing preconditions apply to video pairs only
        run.check("CFR / sync preconditions shown", "Preconditions" in run.step["notes"]["alignment"])
    if expect_geometry:
        for label in ("Mean IoU", "centre distance", "confidence difference"):
            run.check(f"'{label}' shown", label.lower() in summary.lower())
        run.check("time-series graph (IoU / centre distance / confidence) drawn by Plotly",
                  plot_rendered(page, "timeseries-plot"))
        run.check("detection status timeline drawn by Plotly", plot_rendered(page, "status-plot"))
        size = image_loaded(page, "comparison-image")
        run.check("side-by-side frame with boxes displayed", size is not None,
                  f"{size['width']}x{size['height']}" if size else "no image")
    else:
        run.check("geometric metrics disabled for different resolutions",
                  "Geometric metrics are disabled" in summary)
    run.shot(page, shot)
    if expect_geometry:
        run.shot(page, f"{shot}_timeseries", selector="#timeseries-plot")
        run.shot(page, f"{shot}_status", selector="#status-plot")
        run.shot(page, f"{shot}_frame", selector="#comparison-image")
    return summary


def set_threshold(page: Page, value: float) -> None:
    """Type the value into the slider's number box and leave it (Tab), as a user would.

    Gradio's slider re-evaluates on 'release', which it fires on pointer-up over
    the track or when the number box loses focus.
    """
    box = page.locator("#score-slider input[type=number]")
    box.fill(f"{value:.2f}")
    box.press("Tab")


def step_threshold(run: Run, page: Page) -> None:
    run.begin("threshold", "Change the confidence threshold 0.50 -> 0.30 -> 0.50 (no re-inference)")
    before = text_of(page, "summary-md")
    run.timing("rescore_to_0.30", run_job(page, lambda: set_threshold(page, 0.30), "summary-md", timeout=120_000))
    after = text_of(page, "summary-md")
    value = float(page.locator("#score-slider input[type=range]").input_value())
    run.step["notes"].update({"value_set": value, "summary_at_0.50": before, "summary_at_0.30": after})
    run.check("slider moved to 0.30", abs(value - 0.30) < 1e-6, f"{value:.2f}")
    run.check("summary re-evaluated (counts changed)", after != before)
    run.shot(page, "06_threshold_low")
    run.timing("rescore_back_to_0.50", run_job(page, lambda: set_threshold(page, 0.50), "summary-md", timeout=120_000))
    run.check("back at 0.50 gives the original summary", text_of(page, "summary-md") == before)


def step_export(run: Run, page: Page, name: str, shot: str) -> None:
    run.begin(name, "Export CSV + manifest + annotated MP4 and download them in the browser")
    cb = page.locator("#want-video input[type=checkbox]")
    if not cb.is_checked():
        cb.check()
    run.timing("export_click_to_files",
               run_job(page, lambda: page.locator("#export-btn").click(), "export-files"))
    expect(page.locator("#export-files a[href]").first).to_be_attached(timeout=60_000)
    files = download_files(run, page, "export-files", name)
    for want in ("frames.csv", "summary.csv", "detections.csv", "manifest.json"):
        run.check(f"{want} downloaded and non-empty", files.get(want, 0) > 0, f"{files.get(want, 0)} B")
    state = video_state(page, "export-video")
    run.step["notes"]["video"] = state
    run.check("annotated comparison MP4 plays in the browser", state["readyState"] >= 2,
              f"{state['width']}x{state['height']}, {state['duration']:.1f}s")
    path, n, s = fetch(page, state["src"], run.dl / name)
    run.step["files"][f"{name}/{path.name}"] = n
    run.timing("download_video", s)
    manifest = json.loads((run.dl / name / "manifest.json").read_text(encoding="utf-8"))
    rt = manifest.get("runtime", {})
    run.step["notes"]["manifest_excerpt"] = {
        "app_git_commit": manifest.get("app_git_commit"), "model_revision": manifest.get("model_revision"),
        "device": rt.get("device") or manifest.get("resolved", {}).get("device"),
    }
    run.check("manifest records the app commit", len(str(manifest.get("app_git_commit", ""))) == 40)
    run.check("manifest records CUDA / T4", "cuda" in json.dumps(manifest) and "T4" in json.dumps(manifest))
    run.shot(page, shot)


def step_settings(run: Run, page: Page) -> None:
    run.begin("settings", "Model & run settings tab")
    open_tab(page, "Model & run settings")
    body = page.locator("#tab-settings").inner_text()
    run.check("pinned model revision shown", "282494075698cab9faa1096ae26856890030c817" in body)
    run.shot(page, "11_settings")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://localhost:7860/")
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--channel", default="msedge", help="installed browser channel (msedge / chrome); '' = bundled")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--skip-perf", action="store_true", help="skip the 20 s 1080p single + pair runs")
    ap.add_argument("--expect-stop-at", default=None,
                    help="also check the auto-stop banner shows this time, e.g. '2026-12-03 22:00 JST'")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):   # Windows consoles default to cp932 / cp1252
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    inputs, out = Path(args.inputs), Path(args.out)
    run = Run(out)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=args.channel or None, headless=not args.headed)
        run.results["browser_version"] = browser.version
        run.results["client_os"] = f"{platform.system()} {platform.release()} ({platform.version()})"
        # English UI strings regardless of the PC's locale (button labels, number formats)
        context = browser.new_context(viewport={"width": 1400, "height": 1000}, locale="en-US")
        page = context.new_page()
        page.set_default_timeout(120_000)
        page.on("console", lambda m: m.type == "error" and run.results["console_errors"].append(m.text[:300]))
        steps = [
            lambda: step_home(run, page, args.url, args.expect_stop_at),
            lambda: step_single(run, page, inputs, "single_image", "still_real.jpg", expect_persons=1,
                                video=False, shot="02_single_image"),
            lambda: step_single(run, page, inputs, "single_image_multi", "still_multi.jpg", expect_persons=2,
                                video=False, shot="03_single_image_multi"),
            lambda: step_single(run, page, inputs, "single_video", "clip_real.mp4", expect_persons=None,
                                video=True, shot="04_single_video"),
            lambda: step_compare(run, page, inputs, "compare_video", "clip_real.mp4", "clip_gen.mp4",
                                 shot="05_compare_video"),
            lambda: step_threshold(run, page),
            lambda: step_export(run, page, "export_video", "07_export"),
            lambda: step_compare(run, page, inputs, "compare_image", "still_real.jpg", "still_gen.jpg",
                                 shot="09_compare_image"),
            lambda: step_compare(run, page, inputs, "compare_resolution_guard", "still_real.jpg",
                                 "still_gen_half.jpg", shot="10_resolution_guard", expect_geometry=False),
            lambda: step_settings(run, page),
        ]
        if not args.skip_perf:
            steps += [
                lambda: step_single(run, page, inputs, "perf_single_video", "perf_real.mp4", expect_persons=None,
                                    video=True, shot="12_perf_single"),
                lambda: step_compare(run, page, inputs, "perf_compare_video", "perf_real.mp4", "perf_gen.mp4",
                                     shot="13_perf_compare"),
                lambda: step_export(run, page, "perf_export", "14_perf_export"),
            ]
        for fn in steps:
            try:
                fn()
            except Exception as exc:  # keep going; the failure is recorded
                run.check("step completed without error", False, f"{type(exc).__name__}: {exc}"[:400])
                traceback.print_exc()
                try:
                    run.shot(page, f"error_{run.step['name']}")
                except Exception:
                    pass
            finally:
                run.save()
        browser.close()

    run.save()
    print(f"\n{run.results['passed']}/{run.results['total']} checks passed -> {out / 'results.json'}")
    return 0 if run.results["passed"] == run.results["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
