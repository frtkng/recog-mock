"""MVP2 technical verification (Step 4): exploratory runs against the NIM.

  python -m cosmos_mvp.verify [--out /app/outputs/verify] [--quick]

Cases (each saved as a normal run, plus summary.json / summary.md / thumbs/):
  official_*      the official cookbook assets with the official prompts verbatim
  grounding_*     person / vehicle / two-wheeler / traffic sign / traffic light on each sample
  vqa_*           the preset categories that fit each sample
  degrade_*       pairs: original (real) vs a deliberately degraded copy (generated),
                  incl. a no-op re-encode as the control
  orientation     a photo stored sideways (EXIF) sent as-is vs upright
  repeat_*        the same requests 5 times (variation at the default sampling)

This explores the model's behaviour; it is not a formal benchmark. The summary
records what the model returned; judging correctness is left to people.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps

from .client import NimClient
from .config import Settings
from .evaluate import EvalRequest, evaluate
from .images import load_image
from .samples import degrade, fetch
from .store import save_run
from .vqa import Question, load_presets

TARGETS = ["person", "vehicle", "two-wheeler (bicycle or motorcycle)", "traffic sign", "traffic light"]
VQA_PLAN = {
    "niigata_road": ["lane_markings", "road_markings", "traffic_signs"],
    "seattle_street": ["vehicles", "turn_signals", "brake_lights", "road_markings"],
    "speed35": ["traffic_signs", "traffic_lights", "vehicles"],
    "shibuya_crossing": ["pedestrians", "traffic_lights"],
}
#: (sample, grounding target, question ids, degradations)
DEGRADE_PLAN = [
    ("speed35", "speed limit sign", ["sign.speed_present", "sign.speed_value", "sign.content"],
     ["reencode", "blur4", "blur10", "contrast0.4", "cover_partial", "cover_full"]),
    ("seattle_street", "car", ["veh.count", "veh.types", "veh.artifacts"],
     ["reencode", "blur6", "saturation0", "cover_partial", "cover_full"]),
    ("niigata_road", "crosswalk", ["rsm.crosswalk", "rsm.stripes", "lane.left_type", "lane.colors", "rsm.arrows"],
     ["reencode", "blur6", "contrast0.4", "saturation0", "cover_full"]),
    ("shibuya_crossing", "person", ["ped.visible", "ped.count"], ["reencode", "blur6"]),
]
OFFICIAL_GROUNDING_TEMPLATE = "Locate the accurate bounding box of the {target} as a whole. Return a json."


def _largest_box(run: dict, role: str, target: str) -> list[int] | None:
    boxes = [b["bbox_px"] for g in run["results"][role]["grounding"] if g["target"] == target and g["repeat"] == 0
             for b in g["boxes"] if b["valid"]]
    if not boxes:
        return None
    b = max(boxes, key=lambda x: (x[2] - x[0]) * (x[3] - x[1]))
    return [int(v) for v in b]


def _degrade(src: Path, kind: str, box: list[int] | None, out_dir: Path) -> Path | None:
    out = out_dir / f"{src.stem}__{kind}.jpg"
    if kind == "reencode":
        return degrade(src, out)
    if kind.startswith("blur"):
        return degrade(src, out, blur=float(kind[4:]))
    if kind.startswith("contrast"):
        return degrade(src, out, contrast=float(kind[8:]))
    if kind.startswith("saturation"):
        return degrade(src, out, saturation=float(kind[10:]))
    if kind.startswith("cover"):
        if box is None:
            return None
        return degrade(src, out, covers=[tuple(box)], partial=kind == "cover_partial")
    raise ValueError(kind)


def _summarize(name: str, run: dict, note: str = "") -> dict:
    roles = {}
    for role, res in run["results"].items():
        roles[role] = {
            "image": {k: run["images"][role][k] for k in ("name", "width", "height", "sha256")},
            "grounding": [{"target": g["target"], "repeat": g["repeat"], "status": g["status"], "detail": g["detail"],
                           "n_valid": sum(b["valid"] for b in g["boxes"]),
                           "boxes_norm": [b["bbox_norm"] for b in g["boxes"]], "elapsed_s": g["elapsed_s"],
                           "completion_tokens": (g["response"].get("usage") or {}).get("completion_tokens"),
                           "answer_head": (g["answer"] or "")[:300] if g["status"] != "detected" else ""}
                          for g in res["grounding"]],
            "vqa": [{"id": v["question_id"], "question": v["question"], "repeat": v["repeat"], "status": v["status"],
                     "answer": (v["answer"] or v.get("detail") or "")[:1500], "elapsed_s": v["elapsed_s"],
                     "prompt_tokens": (v["response"].get("usage") or {}).get("prompt_tokens"),
                     "completion_tokens": (v["response"].get("usage") or {}).get("completion_tokens")}
                    for v in res["vqa"]],
        }
    out = {"case": name, "note": note, "run_id": run["run_id"], "mode": run["mode"], "fake": run["fake"],
           "elapsed_s": run["elapsed_s"], "roles": roles}
    if run.get("comparison"):
        out["comparison"] = run["comparison"]
    return out


def _thumbs(run_dir: Path, run: dict, name: str, thumbs: Path) -> list[str]:
    names = []
    for role in run["results"]:
        rel = run["artifacts"].get(f"{role}_annotated")
        if not rel:
            continue
        with Image.open(run_dir / rel) as im:
            im = im.convert("RGB")
            im.thumbnail((900, 900))
            fn = f"{name}__{role}.jpg"
            im.save(thumbs / fn, quality=82)
            names.append(fn)
    return names


def _markdown(summary: dict) -> str:
    lines = [f"# MVP2 verification {summary['started_at']}", "",
             f"backend: {summary['backend']['label']} · fake: {summary['backend']['fake']}", ""]
    t = summary["timing"]
    lines += [f"requests: {t['n']} · latency s: min {t['min']} / median {t['median']} / max {t['max']} · "
              f"total wall {summary['wall_s']} s", ""]
    for c in summary["cases"]:
        lines.append(f"## {c['case']} ({c['mode']}, run {c['run_id']}, {c['elapsed_s']} s){' — ' + c['note'] if c['note'] else ''}")
        for role, r in c["roles"].items():
            im = r["image"]
            lines.append(f"### {role}: {im['name']} {im['width']}x{im['height']}")
            for g in r["grounding"]:
                rep = f" r{g['repeat'] + 1}" if g["repeat"] else ""
                lines.append(f"- [G{rep}] {g['target']}: **{g['status']}** n={g['n_valid']} {g['elapsed_s']}s "
                             f"{g['boxes_norm'][:6]}{' …' if len(g['boxes_norm']) > 6 else ''} {g['answer_head']}")
            for v in r["vqa"]:
                rep = f" r{v['repeat'] + 1}" if v["repeat"] else ""
                ans = v["answer"].replace("\n", " ⏎ ")
                lines.append(f"- [Q{rep}] {v['id'] or 'free'}: {v['question']} → ({v['status']}, {v['elapsed_s']}s) {ans}")
        if c.get("comparison"):
            for rep in c["comparison"]["per_repeat"]:
                for tg in rep["targets"]:
                    lines.append(f"- [C r{rep['repeat'] + 1}] {tg['target']}: {tg['outcome']} real={tg['real_count']} "
                                 f"gen={tg['gen_count']} geometry={tg['geometry']} IoU={tg['iou']} "
                                 f"dx={tg['center_dx_px']} dy={tg['center_dy_px']}")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m cosmos_mvp.verify", description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=None)
    ap.add_argument("--samples", default=None, help="sample directory (default <out>/../samples)")
    ap.add_argument("--quick", action="store_true", help="a few cases only (local check with the fake NIM)")
    a = ap.parse_args(argv)
    settings = Settings.from_env()
    out_root = Path(a.out) if a.out else settings.output_dir / "verify"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    base = out_root / stamp
    runs_dir, thumbs, deg_dir = base / "runs", base / "thumbs", base / "degraded"
    for d in (runs_dir, thumbs, deg_dir):
        d.mkdir(parents=True, exist_ok=True)
    client = NimClient(settings.nim_url, settings.request_timeout_s)
    backend = client.describe()
    if not (backend.reachable and backend.ready):
        print(f"error: NIM not ready at {settings.nim_url}: {backend.error}", file=sys.stderr)
        return 1
    catalog = load_presets(settings.presets_dir)
    sample_dir = Path(a.samples) if a.samples else out_root.parent / "samples"
    paths = {p.stem: p for p in fetch(sample_dir)}
    cases: list[dict] = []
    latencies: list[float] = []
    t_start = time.perf_counter()

    def run(name: str, images: dict[str, Path], targets=(), questions=(), template=None, repeat=1, note=""):
        imgs = {r: load_image(p) for r, p in images.items()}
        req = EvalRequest(list(targets), list(questions), repeat=repeat)
        if template:
            req.grounding_template = template
        print(f"[{time.perf_counter() - t_start:7.1f}s] {name}", file=sys.stderr, flush=True)
        r = evaluate(client, imgs, req, backend, settings)
        d = save_run(r, imgs, runs_dir)
        s = _summarize(name, r, note)
        s["thumbs"] = _thumbs(d, r, name, thumbs)
        cases.append(s)
        for res in r["results"].values():
            latencies.extend(x["elapsed_s"] for x in res["grounding"] + res["vqa"] if x["status"] != "api_error")
        return r

    def qs(*ids):
        return [catalog.question(i) for i in ids]

    # 1. official examples, prompts verbatim (no added instruction)
    run("official_grounding", {"single": paths["official_grounding_2d"]}, ["load"], template=OFFICIAL_GROUNDING_TEMPLATE,
        note="official case grounding_2d prompt verbatim")
    run("official_caption", {"single": paths["official_robot_153"]},
        questions=[Question(None, "Caption the image in detail.", None, "")], note="official case image_caption verbatim")
    if a.quick:
        run("grounding_speed35", {"single": paths["speed35"]}, TARGETS[:2])
        g = run("degrade_probe", {"single": paths["speed35"]}, ["speed limit sign"])
        box = _largest_box(g, "single", "speed limit sign")
        p = _degrade(paths["speed35"], "cover_full", box, deg_dir)
        if p:
            run("degrade_speed35_cover_full", {"real": paths["speed35"], "generated": p}, ["speed limit sign"],
                qs("sign.speed_value"))
    else:
        # 2. grounding, 3. VQA
        for key in VQA_PLAN:
            run(f"grounding_{key}", {"single": paths[key]}, TARGETS)
        for key, cats in VQA_PLAN.items():
            run(f"vqa_{key}", {"single": paths[key]}, questions=[q for c in cats for q in catalog.category(c).questions],
                note="categories: " + ", ".join(cats))
        # 4. degradations
        for key, target, qids, kinds in DEGRADE_PLAN:
            probe = run(f"degrade_{key}_probe", {"single": paths[key]}, [target], note="box for the cover degradations")
            box = _largest_box(probe, "single", target)
            for kind in kinds:
                p = _degrade(paths[key], kind, box, deg_dir)
                if p is None:
                    cases.append({"case": f"degrade_{key}_{kind}", "note": f"skipped: no '{target}' box", "mode": "skip",
                                  "run_id": "", "elapsed_s": 0, "roles": {}, "fake": backend.fake})
                    continue
                run(f"degrade_{key}_{kind}", {"real": paths[key], "generated": p}, [target], qs(*qids),
                    note=f"{kind}" + (f" box={box}" if kind.startswith("cover") else ""))
        # 5. orientation: stored sideways (EXIF) vs upright
        src = paths["intersection_night"]
        upright = deg_dir / "intersection_night__upright.jpg"
        with Image.open(src) as im:
            ImageOps.exif_transpose(im).convert("RGB").save(upright, quality=95)
        run("orientation_intersection_night", {"real": upright, "generated": src}, ["traffic light"],
            qs("tl.visible", "tl.colors", "rsm.crosswalk"), note="real = upright copy, generated = as stored (EXIF rotated)")
        # 6. repeats
        run("repeat_speed35", {"single": paths["speed35"]}, ["traffic sign"], qs("sign.speed_value", "sign.list"), repeat=5)
        run("repeat_niigata_road", {"single": paths["niigata_road"]}, ["vehicle"], qs("lane.left_type", "rsm.list"), repeat=5)

    summary = {
        "started_at": stamp, "wall_s": round(time.perf_counter() - t_start, 1),
        "backend": {"label": backend.label, "fake": backend.fake, "model": backend.model,
                    "metadata": backend.metadata, "version": backend.version},
        "timing": {"n": len(latencies), "min": min(latencies, default=None),
                   "median": round(statistics.median(latencies), 3) if latencies else None,
                   "max": max(latencies, default=None)},
        "cases": cases,
    }
    (base / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    (base / "summary.md").write_text(_markdown(summary), encoding="utf-8")
    print(base)
    return 0


if __name__ == "__main__":
    sys.exit(main())
