"""Save, list and reload evaluation runs (manifest.json + CSV + annotated images + zip).

A reloaded run is shown as stored ("source": "saved") and never re-sent to the model,
so re-display and re-inference cannot be confused.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path

from PIL import Image

from .images import PALETTE, ImageInput, draw_boxes

FAKE_BANNER = "FAKE NIM - test output, no model"
PREVIEW_MAX = 1600
_RUN_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")


def annotate(image: ImageInput, grounding: list[dict], targets: list[str], repeat: int = 0, fake: bool = False) -> bytes:
    colours = {t.strip(): PALETTE[i % len(PALETTE)] for i, t in enumerate(targets)}
    boxes = []
    for g in grounding:
        if g["repeat"] != repeat:
            continue
        for i, b in enumerate(b for b in g["boxes"] if b["valid"]):
            boxes.append((b["bbox_px"], f"{g['target']} {i + 1}", colours.get(g["target"], PALETTE[0])))
    return draw_boxes(image, boxes, banner=FAKE_BANNER if fake else "")


def _box_rows(run: dict) -> list[dict]:
    rows = []
    for role, res in run["results"].items():
        for g in res["grounding"]:
            if not g["boxes"]:
                rows.append({"run_id": run["run_id"], "role": role, "repeat": g["repeat"], "target": g["target"],
                             "status": g["status"], "box_index": "", "valid": "", "issue": "", "raw_label": "",
                             "x1_norm": "", "y1_norm": "", "x2_norm": "", "y2_norm": "",
                             "x1_px": "", "y1_px": "", "x2_px": "", "y2_px": "", "elapsed_s": g["elapsed_s"]})
            for i, b in enumerate(g["boxes"]):
                n = b["bbox_norm"] or [""] * 4
                p = b["bbox_px"] or [""] * 4
                rows.append({"run_id": run["run_id"], "role": role, "repeat": g["repeat"], "target": g["target"],
                             "status": g["status"], "box_index": i + 1, "valid": b["valid"], "issue": b["issue"] or "",
                             "raw_label": b["raw_label"] or "",
                             "x1_norm": n[0], "y1_norm": n[1], "x2_norm": n[2], "y2_norm": n[3],
                             "x1_px": p[0], "y1_px": p[1], "x2_px": p[2], "y2_px": p[3], "elapsed_s": g["elapsed_s"]})
    return rows


def _vqa_rows(run: dict) -> list[dict]:
    return [{"run_id": run["run_id"], "role": role, "repeat": v["repeat"], "question_id": v["question_id"] or "",
             "question": v["question"], "status": v["status"], "answer": v["answer"] or "",
             "finish_reason": v["finish_reason"] or "", "elapsed_s": v["elapsed_s"]}
            for role, res in run["results"].items() for v in res["vqa"]]


def _comparison_rows(run: dict) -> list[dict]:
    rows = []
    for rep in (run.get("comparison") or {}).get("per_repeat", []):
        for t in rep["targets"]:
            rows.append({"run_id": run["run_id"], "repeat": rep["repeat"], **t})
    return rows


def _csv(rows: list[dict]) -> str:
    if not rows:
        return ""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def save_run(run: dict, images: dict[str, ImageInput], out_dir: str | Path) -> Path:
    """Write the run directory and its zip; returns the run directory."""
    d = Path(out_dir) / run["run_id"]
    (d / "images").mkdir(parents=True, exist_ok=False)
    artifacts = {}
    for role, img in images.items():
        name = f"images/{role}_annotated.png"
        png = annotate(img, run["results"][role]["grounding"], run["request"]["targets"], 0, run["fake"])
        (d / name).write_bytes(png)
        artifacts[f"{role}_annotated"] = name
        # The page shows a small JPEG (full-size PNGs are several MB each over the SSM tunnel);
        # the lossless PNG stays in the run directory and the zip.
        preview = f"images/{role}_preview.jpg"
        with Image.open(io.BytesIO(png)) as im:
            im = im.convert("RGB")
            im.thumbnail((PREVIEW_MAX, PREVIEW_MAX))
            im.save(d / preview, format="JPEG", quality=85)
        artifacts[f"{role}_preview"] = preview
    with (d / "raw_responses.jsonl").open("w", encoding="utf-8") as f:
        for role, res in run["results"].items():
            for item in res["grounding"] + res["vqa"]:
                key = item.get("target") or item.get("question_id") or item.get("question")
                f.write(json.dumps({"role": role, "repeat": item["repeat"], "kind": item["kind"], "key": key,
                                    "response": item["response"]}, ensure_ascii=False) + "\n")
    for name, rows in (("boxes.csv", _box_rows(run)), ("vqa.csv", _vqa_rows(run)),
                       ("comparison.csv", _comparison_rows(run))):
        if rows:
            (d / name).write_text(_csv(rows), encoding="utf-8")
            artifacts[name.removesuffix(".csv")] = name
    artifacts["raw_responses"] = "raw_responses.jsonl"
    run["artifacts"] = artifacts
    (d / "manifest.json").write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
    with zipfile.ZipFile(d / f"{run['run_id']}.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(d.rglob("*")):
            if p.is_file() and p.suffix != ".zip":
                z.write(p, f"{run['run_id']}/{p.relative_to(d)}")
    return d


def zip_path(run_dir: Path) -> Path:
    return run_dir / f"{run_dir.name}.zip"


def list_runs(out_dir: str | Path, limit: int = 50) -> list[dict]:
    out = []
    root = Path(out_dir)
    if not root.is_dir():
        return out
    for d in sorted((p for p in root.iterdir() if p.is_dir() and _RUN_ID.match(p.name)), reverse=True)[:limit]:
        try:
            m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"run_id": m["run_id"], "created_at": m["created_at"], "mode": m["mode"],
                    "backend": m.get("backend_label", ""), "fake": m.get("fake", False),
                    "images": " / ".join(f"{r}: {i['name']}" for r, i in m["images"].items())})
    return out


def load_run(out_dir: str | Path, run_id: str) -> tuple[dict, Path]:
    """The stored manifest, marked as a re-display (no inference happens)."""
    if not _RUN_ID.match(run_id):
        raise ValueError(f"not a run id: {run_id!r}")
    d = Path(out_dir) / run_id
    run = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    run["source"] = "saved"
    return run, d
