#!/usr/bin/env python3
"""Browser E2E for the MVP2 UI with Playwright (a real browser, as a user would).

Intended to run on the Windows PC with Microsoft Edge against the SSM tunnel, like
the MVP1 E2E (docs/deploy_ec2.md section 7.4):

    Edge -> http://localhost:7860 -> SSM tunnel -> instance 127.0.0.1:7860 -> app -> NIM (GPU)

    python e2e_browser.py --url http://localhost:7860/ --inputs DIR --out DIR [--expect real|fake]
                          [--expect-stop-at "2026-12-12 22:00 JST"] [--headed]

DIR holds real.jpg, gen.jpg (same size as real.jpg), gen_small.jpg (another size) and
not_an_image.png (text). Writes OUT/results.json, OUT/screenshots/, OUT/downloads/.
Exit code 0 only if every check passed. Needs only `pip install playwright`.
Self-contained on purpose (no import of the app), so it runs on the client PC.
"""

from __future__ import annotations

import argparse
import io
import json
import platform
import sys
import time
import traceback
import zipfile
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright
from playwright.sync_api import TimeoutError as PWTimeout

#: Element ids this script relies on (cosmos_mvp/ui.py defines them; a unit test keeps them in sync).
ELEMENT_IDS = (
    "backend-banner", "refresh-backend", "targets", "preset-category", "preset-questions", "add-selected",
    "add-category", "clear-questions", "questions", "tab-pair", "tab-single", "tab-saved",
    "real-file", "gen-file", "real-scene", "run-pair", "pair-status", "pair-real-image", "pair-gen-image",
    "pair-comparison", "pair-vqa", "pair-zip",
    "single-file", "run-single", "single-status", "single-image", "single-boxes", "single-vqa", "single-zip",
    "saved-run", "refresh-runs", "show-saved", "saved-status",
    "scheduled-stop",  # only on a host with auto-stop (checked with --expect-stop-at)
)
LONG = 30 * 60 * 1000


class Run:
    def __init__(self, out: Path) -> None:
        self.out, self.shots, self.dl = out, out / "screenshots", out / "downloads"
        self.shots.mkdir(parents=True, exist_ok=True)
        self.dl.mkdir(parents=True, exist_ok=True)
        self.results: dict = {"started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "steps": [], "console_errors": []}
        self.step: dict = {}

    def begin(self, name: str, title: str) -> None:
        self.step = {"name": name, "title": title, "checks": [], "timings": {}, "notes": {}}
        self.results["steps"].append(self.step)
        print(f"== {name}: {title}", flush=True)

    def check(self, what: str, ok: bool, detail: str = "") -> bool:
        self.step["checks"].append({"check": what, "ok": bool(ok), "detail": detail[:500]})
        print(f"  [{'PASS' if ok else 'FAIL'}] {what}{' -- ' + detail[:200] if detail else ''}", flush=True)
        return ok

    def shot(self, page: Page, name: str, selector: str | None = None) -> None:
        path = self.shots / f"{name}.png"
        (page.locator(selector).screenshot(path=str(path)) if selector else page.screenshot(path=str(path), full_page=True))
        self.step.setdefault("screenshots", []).append(path.name)

    def save(self) -> None:
        checks = [c for s in self.results["steps"] for c in s["checks"]]
        self.results.update(total=len(checks), passed=sum(c["ok"] for c in checks),
                            finished=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        (self.out / "results.json").write_text(json.dumps(self.results, indent=2, ensure_ascii=False), encoding="utf-8")


def upload(page: Page, elem_id: str, path: Path) -> None:
    comp = page.locator(f"#{elem_id}")
    if comp.locator("input[type=file]").count() == 0:
        comp.locator("button.icon-button").first.click()
        comp.locator("input[type=file]").wait_for(state="attached", timeout=30_000)
    with page.expect_response(lambda r: r.url.split("?")[0].endswith("/gradio_api/upload")
                              and r.request.method == "POST", timeout=LONG) as info:
        comp.locator("input[type=file]").set_input_files(str(path))
    if not info.value.ok:
        raise RuntimeError(f"upload of {path.name} failed: HTTP {info.value.status}")
    expect(comp.locator(f'td.filename[aria-label="{path.name}"]')).to_be_attached(timeout=60_000)


def run_job(page: Page, action, watch_id: str, timeout: int = LONG) -> float:
    tracker = f"#{watch_id} [data-testid=status-tracker]"
    busy = "sel => { const t = document.querySelector(sel); return !!t && !t.classList.contains('hide'); }"
    idle = "sel => { const t = document.querySelector(sel); return !t || t.classList.contains('hide'); }"
    t0 = time.perf_counter()
    action()
    try:
        page.wait_for_function(busy, arg=tracker, timeout=15_000)
    except PWTimeout:
        pass
    page.wait_for_function(idle, arg=tracker, timeout=timeout)
    return round(time.perf_counter() - t0, 2)


def image_loaded(page: Page, elem_id: str, timeout: int = 60_000) -> dict | None:
    page.locator(f"#{elem_id}").scroll_into_view_if_needed()
    try:
        page.wait_for_function("id => { const i = document.querySelector('#' + id + ' img');"
                               " return i && i.complete && i.naturalWidth > 0; }", arg=elem_id, timeout=timeout)
    except PWTimeout:
        return None
    return page.eval_on_selector(f"#{elem_id} img", "i => ({width: i.naturalWidth, height: i.naturalHeight})")


def table_text(page: Page, elem_id: str) -> str:
    """Rendered text of a Dataframe (Gradio 6 renders header and body in separate tables)."""
    loc = page.locator(f"#{elem_id}")
    loc.scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    return loc.inner_text()


def choose(page: Page, elem_id: str, text: str) -> None:
    """Pick a Dropdown option by its visible text (type to filter, click the match)."""
    box = page.locator(f"#{elem_id} input").first
    box.click()   # opens the listbox (role=listbox, items li[data-testid=dropdown-option])
    box.fill(text)
    page.locator("li[data-testid=dropdown-option]", has_text=text).first.click()


def download_zip(run: Run, page: Page, elem_id: str, sub: str) -> dict | None:
    hrefs = [h for h in page.eval_on_selector_all(f"#{elem_id} a[href]", "els => els.map(e => e.href)") if "file=" in h]
    if not hrefs:
        return None
    resp = page.request.get(hrefs[0], timeout=LONG)
    body = resp.body()
    (run.dl / sub).mkdir(parents=True, exist_ok=True)
    name = hrefs[0].rsplit("/", 1)[-1]
    (run.dl / sub / name).write_bytes(body)
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        manifest_name = next(n for n in z.namelist() if n.endswith("/manifest.json"))
        manifest = json.loads(z.read(manifest_name))
        run.step["notes"][f"{sub}_zip"] = {"name": name, "bytes": len(body), "files": len(z.namelist())}
    return manifest


def set_textbox(page: Page, elem_id: str, value: str) -> None:
    box = page.locator(f"#{elem_id} textarea, #{elem_id} input").first
    box.fill(value)
    box.blur()


def step_home(run: Run, page: Page, url: str, expect_kind: str, stop_at: str | None) -> None:
    run.begin("home", "page loads; backend banner says what answers")
    page.goto(url, wait_until="domcontentloaded")
    banner = page.locator("#backend-banner")
    expect(banner).to_be_visible(timeout=120_000)
    text = banner.inner_text()
    if expect_kind == "real":
        run.check("banner shows the real Cosmos3 Reasoner NIM", "Cosmos3 Reasoner NIM" in text and "FAKE" not in text, text)
        run.check("NIM is ready", "not ready" not in text, text)
    else:
        run.check("banner shows FAKE NIM", "FAKE NIM" in text, text)
    if stop_at:
        stop = page.locator("#scheduled-stop")
        run.check("auto-stop time is shown", stop.count() > 0 and stop_at in stop.inner_text(),
                  stop.inner_text() if stop.count() else "missing")
    run.shot(page, "01_home")


def step_presets(run: Run, page: Page) -> None:
    run.begin("presets", "choose a category, add questions, edit one")
    page.get_by_role("button", name="Clear questions").click()
    choose(page, "preset-category", "E. Traffic signs")
    boxes = page.locator("#preset-questions label")
    expect(boxes.first).to_be_visible(timeout=30_000)
    run.check("category lists its questions", boxes.count() == 10, f"{boxes.count()} questions")
    boxes.filter(has_text="sign.speed_present").click()
    boxes.filter(has_text="sign.speed_value").click()
    page.get_by_role("button", name="Add selected questions").click()
    q = page.locator("#questions textarea")
    expect(q).to_have_value("Is there a speed limit sign?\nWhat speed limit is indicated by the visible sign?", timeout=30_000)
    run.check("selected presets were added", True)
    set_textbox(page, "questions", q.input_value() + "\nIs the sign partially hidden by another object?")
    run.check("free-form question appended", q.input_value().count("\n") == 2, q.input_value())
    run.shot(page, "02_presets")


def step_pair(run: Run, page: Page, inputs: Path, name: str, gen: str, expect_kind: str, geometry: bool) -> dict:
    run.begin(name, f"real vs {gen}")
    page.get_by_role("tab", name="Real vs generated").click()
    set_textbox(page, "targets", "traffic sign, vehicle")
    upload(page, "real-file", inputs / "real.jpg")
    upload(page, "gen-file", inputs / gen)
    set_textbox(page, "real-scene", "e2e-scene")
    t = run_job(page, lambda: page.locator("#run-pair").click(), "pair-status")
    run.step["timings"]["run_s"] = t
    status = page.locator("#pair-status").inner_text()
    run.check("new inference run", "New inference run" in status, status[:300])
    run.check("fake marking matches the backend", ("FAKE NIM output" in status) == (expect_kind == "fake"))
    if geometry:
        run.check("no resolution warning for same-size images", "Resolutions differ" not in status)
    else:
        run.check("resolution guard shown", "Resolutions differ" in status and "not computed" in status, status[:300])
    for side in ("pair-real-image", "pair-gen-image"):
        dims = image_loaded(page, side)
        run.check(f"{side} rendered", bool(dims), str(dims))
    cmp_text = table_text(page, "pair-comparison")
    run.check("comparison table lists both targets", "traffic sign" in cmp_text and "vehicle" in cmp_text, cmp_text[:300])
    if geometry:
        run.check("geometry column filled", any(g in cmp_text for g in ("computed", "ambiguous", "not_applicable")),
                  cmp_text[:300])
    else:
        run.check("no IoU across resolutions", "computed" not in cmp_text and
                  ("resolution_mismatch" in cmp_text or "not_applicable" in cmp_text), cmp_text[:300])
    vqa_text = table_text(page, "pair-vqa")
    run.check("VQA side by side for the 3 questions", all(q in vqa_text for q in (
        "Is there a speed limit sign?", "What speed limit is indicated", "partially hidden")), vqa_text[:400])
    manifest = download_zip(run, page, "pair-zip", name)
    run.check("zip downloaded with manifest.json", manifest is not None)
    if manifest:
        run.check("manifest: fake flag, pair, scene id, params recorded",
                  manifest["fake"] == (expect_kind == "fake") and manifest["mode"] == "pair"
                  and manifest["images"]["real"]["metadata"].get("scene_id") == "e2e-scene"
                  and manifest["request"]["params"]["temperature"] == 0.7,
                  json.dumps({k: manifest[k] for k in ("run_id", "fake", "mode")}))
        run.step["notes"]["run_id"] = manifest["run_id"]
    run.shot(page, f"03_{name}")
    return manifest or {}


def step_single(run: Run, page: Page, inputs: Path, expect_kind: str) -> None:
    run.begin("single", "single image: boxes and answers")
    page.get_by_role("tab", name="Single image").click()
    upload(page, "single-file", inputs / "real.jpg")
    run.step["timings"]["run_s"] = run_job(page, lambda: page.locator("#run-single").click(), "single-status")
    status = page.locator("#single-status").inner_text()
    run.check("new inference run", "New inference run" in status, status[:300])
    run.check("boxes image rendered", bool(image_loaded(page, "single-image")))
    boxes = table_text(page, "single-boxes")
    run.check("boxes table filled", "traffic sign" in boxes and "vehicle" in boxes, boxes[:300])
    vqa = table_text(page, "single-vqa")
    run.check("VQA answers listed", "What speed limit is indicated" in vqa and "answered" in vqa, vqa[:300])
    run.check("zip offered", download_zip(run, page, "single-zip", "single") is not None)
    run.shot(page, "05_single")


def step_saved(run: Run, page: Page, run_id: str) -> None:
    run.begin("saved", "re-display a saved run without inference")
    page.get_by_role("tab", name="Saved runs").click()
    page.get_by_role("button", name="Refresh list").click()
    box = page.locator("#saved-run input").first
    box.click()
    box.fill(run_id)
    option = page.locator("li[data-testid=dropdown-option]", has_text=run_id)
    option.first.wait_for(state="visible", timeout=30_000)
    run.check("the earlier run is listed", option.count() == 1, run_id)
    option.first.click()
    run.step["timings"]["show_s"] = run_job(page, lambda: page.locator("#show-saved").click(), "saved-status")
    status = page.locator("#saved-status").inner_text()
    run.check("marked as loaded, no inference", "Loaded from a saved run" in status and run_id in status, status[:200])
    run.shot(page, "06_saved")


def step_bad_input(run: Run, page: Page, inputs: Path) -> None:
    run.begin("bad_input", "a non-image is refused with a message")
    page.get_by_role("tab", name="Single image").click()
    upload(page, "single-file", inputs / "not_an_image.png")
    page.locator("#run-single").click()
    toast = page.locator(".toast-body, [data-testid=toast-body]").first
    try:
        toast.wait_for(state="visible", timeout=30_000)
        run.check("error toast shown", "not a readable image" in toast.inner_text() or "only PNG" in toast.inner_text(),
                  toast.inner_text()[:200])
    except PWTimeout:
        run.check("error toast shown", False, "no toast")
    run.shot(page, "07_bad_input")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", default="http://localhost:7860/")
    ap.add_argument("--inputs", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--expect", choices=("real", "fake"), default="real")
    ap.add_argument("--expect-stop-at")
    ap.add_argument("--channel", default="msedge")
    ap.add_argument("--headed", action="store_true")
    a = ap.parse_args()
    # The Windows console (cp932 etc.) cannot print the banner's emoji.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass
    run = Run(a.out)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=a.channel or None, headless=not a.headed)
        run.results.update(browser_version=browser.version, url=a.url, expect=a.expect,
                           client_os=f"{platform.system()} {platform.release()}")
        page = browser.new_context(viewport={"width": 1500, "height": 1100}, locale="en-US").new_page()
        page.set_default_timeout(120_000)
        page.on("console", lambda m: m.type == "error" and run.results["console_errors"].append(m.text[:300]))
        state: dict = {}
        steps = [
            lambda: step_home(run, page, a.url, a.expect, a.expect_stop_at),
            lambda: step_presets(run, page),
            lambda: state.update(m=step_pair(run, page, a.inputs, "pair_same_size", "gen.jpg", a.expect, True)),
            lambda: step_pair(run, page, a.inputs, "pair_resolution_guard", "gen_small.jpg", a.expect, False),
            lambda: step_single(run, page, a.inputs, a.expect),
            lambda: step_saved(run, page, (state.get("m") or {}).get("run_id", "?")),
            lambda: step_bad_input(run, page, a.inputs),
        ]
        for fn in steps:
            try:
                fn()
            except Exception as exc:  # record and continue
                run.check("step completed without error", False, f"{type(exc).__name__}: {exc}")
                traceback.print_exc()
                try:
                    run.shot(page, f"error_{run.step.get('name', 'x')}")
                except Exception:
                    pass
            finally:
                run.save()
        browser.close()
    run.save()
    print(f"\n{run.results['passed']}/{run.results['total']} checks passed -> {a.out / 'results.json'}")
    return 0 if run.results["passed"] == run.results["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
