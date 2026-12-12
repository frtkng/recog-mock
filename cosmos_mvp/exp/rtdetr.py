"""Experiment F: RT-DETRv2-L (MVP1's pinned detector) on the same inputs as the Cosmos runs.

  python -m cosmos_mvp.exp.rtdetr EXP.yaml --label L [--samples DIR] [--out DIR] [--threshold 0.5]

Uses app.detector (pinned revision, snapshot verified) and keeps every COCO class, grouped
like the Cosmos grounding targets (person, car, vehicle = car/bus/truck/motorcycle,
two_wheeler = bicycle/motorcycle, traffic_light, stop_sign). Writes results.jsonl in the
runner's format (kind grounding, prompt "rtdetr.<group>", boxes in original pixels, scores
kept) so cosmos_mvp.exp.analyze scores both models the same way. A fixed confidence
threshold is an operating point; confidences are never compared with Cosmos (which has none).
Runs on CPU (no GPU time); timings are CPU timings, not comparable to the NIM's.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

GROUPS = {"person": {"person"}, "car": {"car"}, "vehicle": {"car", "bus", "truck", "motorcycle"},
          "two_wheeler": {"bicycle", "motorcycle"}, "traffic_light": {"traffic light"}, "stop_sign": {"stop sign"}}


def main(argv: list[str] | None = None) -> int:
    import numpy as np
    import torch

    from app.config import InferenceConfig
    from app.detector import PersonDetector
    from ..config import Settings
    from . import spec
    from .runner import VariantCache

    ap = argparse.ArgumentParser(prog="python -m cosmos_mvp.exp.rtdetr")
    ap.add_argument("experiment")
    ap.add_argument("--label", required=True)
    ap.add_argument("--samples", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--repeats", type=int, default=2)
    a = ap.parse_args(argv)

    prompts, dataset = spec.load_prompts(), spec.load_dataset()
    exp = spec.load_experiment(Path(a.experiment) if Path(a.experiment).exists()
                               else spec.CONFIG_DIR / f"{a.experiment}.yaml", prompts, dataset)
    det = PersonDetector(InferenceConfig(device="cpu", raw_score_floor=0.05))
    out = Path(a.out) / f"F_rtdetr__{exp.id}" / a.label
    out.mkdir(parents=True, exist_ok=True)
    cache = VariantCache(exp, dataset, Path(a.samples), out)
    images = [(img, vid) for img in exp.variants for vid in exp.variants[img]]
    manifest = {"schema": "recog-mock/mvp2.1-rtdetr/1", "experiment": exp.id, "threshold": a.threshold,
                "model": det.resolved_info(), "groups": {k: sorted(v) for k, v in GROUPS.items()}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str), encoding="utf-8")
    from PIL import Image
    import io
    with (out / "results.jsonl").open("w", encoding="utf-8") as f:
        for img_id, vid in images:
            img, variant, vdesc = cache.get(img_id, vid)
            from .transforms import load_upright
            arr = np.asarray(load_upright(img.data))
            for r in range(a.repeats):
                t0 = time.perf_counter()
                inputs = det.processor(images=[arr], return_tensors="pt")
                with torch.inference_mode():
                    outputs = det.model(**inputs)
                res = det.processor.post_process_object_detection(
                    outputs, threshold=a.threshold, target_sizes=torch.tensor([arr.shape[:2]]))[0]
                elapsed = round(time.perf_counter() - t0, 3)
                dets = [(det.id2label[int(lab)], [float(v) for v in box], float(sc))
                        for lab, box, sc in zip(res["labels"], res["boxes"], res["scores"])]
                for group, names in GROUPS.items():
                    boxes = [{"valid": True, "bbox_px": b, "bbox_orig": variant.to_original(b), "score": round(sc, 4),
                              "label": lab, "raw_label": lab, "bbox_norm": None, "issue": None}
                             for lab, b, sc in dets if lab in names]
                    rec = {"id": f"{img_id}|{vid}|{group}|{r}", "experiment": f"F_rtdetr__{exp.id}", "label": a.label,
                           "image": img_id, "variant": vid, "prompt": f"rtdetr.{group}",
                           "condition": f"conf{a.threshold}", "repeat": r, "kind": "grounding", "status": "ok",
                           "elapsed_s": elapsed, "input": vdesc, "answer": None,
                           "grounding": {"status": "detected" if boxes else "none_detected", "boxes": boxes}}
                    f.write(json.dumps(rec) + "\n")
            print(img_id, vid, len(dets), "detections", file=sys.stderr)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
