"""Case images for the MVP2.1 report: the input that was actually sent, with the model's boxes.

  python -m cosmos_mvp.exp.cases --results ROOT --samples DIR [--spec cases.yaml] [--out docs/mvp2.1/evidence/cases]

ROOT holds <experiment>/<label>/results.jsonl. For each case in the spec, the input is rebuilt from
the experiment config (original bytes, or the transformed variant) and must match the SHA-256 that the
result recorded, so the picture is exactly what the model saw. The record's boxes are drawn outside
the box edge in magenta with a dark rim (the inside stays visible). An optional zoom region
(normalised to the input) is framed in white and shown enlarged as an inset in the corner farthest
from it. Writes <name>.jpg and cases.json (the record fields the report shows next to each picture).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

import yaml
from PIL import Image, ImageDraw

from . import runner, spec

BOX = (255, 0, 200)
RIM = (20, 20, 20)
FRAME = (255, 255, 255)


def _scaled(box, s, ox=0.0, oy=0.0):
    return [(box[0] - ox) * s, (box[1] - oy) * s, (box[2] - ox) * s, (box[3] - oy) * s]


def _draw_box(d: ImageDraw.ImageDraw, b, w: int, colour=BOX):
    x1, y1, x2, y2 = b
    d.rectangle([x1 - w - 2, y1 - w - 2, x2 + w + 2, y2 + w + 2], outline=RIM, width=2)
    d.rectangle([x1 - w, y1 - w, x2 + w, y2 + w], outline=colour, width=w)


def _corner(panel: tuple[int, int], size: tuple[int, int], avoid, margin: int, prefer: str | None = None) -> tuple[int, int]:
    """Top-left of the inset: `prefer` ("tl", "tr", "bl", "br") or the corner whose inset rectangle
    overlaps `avoid` least (ties: farthest from it)."""
    W, H = panel
    w, h = size
    corners = {"tl": (margin, margin), "tr": (W - w - margin, margin), "bl": (margin, H - h - margin),
               "br": (W - w - margin, H - h - margin)}
    if prefer:
        return tuple(int(v) for v in corners[prefer])
    cx, cy = (avoid[0] + avoid[2]) / 2, (avoid[1] + avoid[3]) / 2
    best = None
    for x, y in corners.values():
        ox = max(0.0, min(x + w, avoid[2]) - max(x, avoid[0]))
        oy = max(0.0, min(y + h, avoid[3]) - max(y, avoid[1]))
        dist = ((x + w / 2 - cx) ** 2 + (y + h / 2 - cy) ** 2) ** 0.5
        key = (ox * oy, -dist)
        if best is None or key < best[0]:
            best = (key, (int(x), int(y)))
    return best[1]


def render(image: Image.Image, boxes: list[list[float]], zoom: list[float] | None = None, *,
           max_side: int = 960, inset_frac: float = 0.42, corner: str | None = None) -> Image.Image:
    """`boxes` in pixels of `image`; `zoom` normalised [x1, y1, x2, y2] of `image`."""
    W, H = image.size
    s = min(1.0, max_side / max(W, H))
    panel = image.resize((round(W * s), round(H * s)), Image.LANCZOS) if s < 1 else image.copy()
    d = ImageDraw.Draw(panel)
    w = max(2, round(max(panel.size) / 320))
    for b in boxes:
        _draw_box(d, _scaled(b, s), w)
    if zoom:
        zx1, zy1, zx2, zy2 = zoom[0] * W, zoom[1] * H, zoom[2] * W, zoom[3] * H
        tw = round(panel.width * inset_frac)
        zs = tw / max(1.0, zx2 - zx1)
        th = round((zy2 - zy1) * zs)
        if th > panel.height * 0.6:   # tall regions: limit by height instead
            th = round(panel.height * 0.6)
            zs = th / max(1.0, zy2 - zy1)
            tw = round((zx2 - zx1) * zs)
        inset = image.crop((round(zx1), round(zy1), round(zx2), round(zy2))).resize((tw, th), Image.LANCZOS)
        di = ImageDraw.Draw(inset)
        for b in boxes:
            _draw_box(di, _scaled(b, zs, zx1, zy1), w)
        frame = _scaled([zx1, zy1, zx2, zy2], s)
        d.rectangle([frame[0] - 3, frame[1] - 3, frame[2] + 3, frame[3] + 3], outline=RIM, width=1)
        d.rectangle([frame[0] - 2, frame[1] - 2, frame[2] + 2, frame[3] + 2], outline=FRAME, width=2)
        x, y = _corner(panel.size, (tw + 6, th + 6), frame, max(6, w * 2), corner)
        d.rectangle([x, y, x + tw + 5, y + th + 5], fill=FRAME, outline=RIM, width=1)
        panel.paste(inset, (x + 3, y + 3))
    return panel


def find_record(results: Path, case: dict) -> dict:
    for line in results.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if (r["image"], r["variant"], r["prompt"], r.get("condition"), r["repeat"]) == (
                case["image"], case["variant"], case["prompt"], case.get("condition", r.get("condition")), case.get("repeat", 0)):
            return r
    raise KeyError(f"{case['name']}: no matching record in {results}")


def build(spec_path: Path, results_root: Path, samples: Path, out: Path) -> list[dict]:
    cases = yaml.safe_load(spec_path.read_text(encoding="utf-8"))["cases"]
    prompts = spec.load_prompts()
    dataset = spec.load_dataset()
    out.mkdir(parents=True, exist_ok=True)
    meta = []
    with tempfile.TemporaryDirectory() as tmp:
        caches: dict[str, runner.VariantCache] = {}
        for case in cases:
            exp_id, label = case["experiment"], case.get("label", "default")
            rec = find_record(results_root / exp_id / label / "results.jsonl", case)
            if exp_id not in caches:
                exp = spec.load_experiment(spec.CONFIG_DIR / f"{exp_id}.yaml", prompts, dataset)
                caches[exp_id] = runner.VariantCache(exp, dataset, samples, Path(tmp) / exp_id)
            _, variant, desc = caches[exp_id].get(case["image"], case["variant"])
            if desc["sha256"] != rec["input"]["sha256"]:
                raise RuntimeError(f"{case['name']}: rebuilt input {desc['sha256'][:12]} != recorded {rec['input']['sha256'][:12]}")
            boxes = [b["bbox_px"] for b in (rec.get("grounding") or {}).get("boxes", []) if b.get("valid") and b.get("bbox_px")]
            render(variant.image, boxes, case.get("zoom"), corner=case.get("corner")).save(out / f"{case['name']}.jpg", quality=85)
            meta.append({
                "name": case["name"], "title": case.get("title", ""), "note": case.get("note", ""),
                "experiment": exp_id, "label": label, "image": case["image"], "variant": case["variant"],
                "prompt": case["prompt"], "condition": rec.get("condition"), "repeat": rec["repeat"],
                "question": (rec.get("prompt_text") or "").split("\n")[0][:240],
                "status": rec["status"], "answer": (rec.get("answer") or rec.get("content") or "")[:400],
                "normalized": (rec.get("normalized") or {}).get("value"), "boxes": len(boxes),
                "input_sha256": rec["input"]["sha256"], "zoom": case.get("zoom"),
            })
    (out / "cases.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m cosmos_mvp.exp.cases")
    ap.add_argument("--spec", type=Path, default=spec.CONFIG_DIR / "cases.yaml")
    ap.add_argument("--results", type=Path, required=True)
    ap.add_argument("--samples", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[2] / "docs" / "mvp2.1" / "evidence" / "cases")
    a = ap.parse_args(argv)
    for m in build(a.spec, a.results, a.samples, a.out):
        print(m["name"], m["status"], m["boxes"], (m["normalized"] or m["answer"])[:60].replace("\n", " "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
