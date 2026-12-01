#!/usr/bin/env python3
"""End-to-end verification without the browser.

Runs the real pipeline over a sample pair, then checks the properties the
application promises:

* the time-correspondence check reports the streams' timing;
* detections are cached at the fixed raw floor, so changing the confidence
  threshold changes the verdict **without any further inference**;
* frames where neither stream sees a person are excluded, not counted;
* CSV / manifest / MP4 exports are produced.

    python scripts/prepare_smoke_samples.py            # once: builds samples/
    python scripts/smoke_test.py                       # uses samples/
    python scripts/smoke_test.py --device cuda         # GPU check on AWS (fails on CPU)

Exits non-zero if any check fails, so it works as a deployment gate.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from app.config import PINNED_MODEL_REVISION, EvalConfig, InferenceConfig  # noqa: E402
from app.detector import load_detector  # noqa: E402
from app.pipeline import (  # noqa: E402
    build_comparison_preview,
    evaluate_comparison,
    export_comparison,
    prepare_comparison,
)
from app.report import alignment_markdown, summary_markdown  # noqa: E402

CHECKS: list[tuple[bool, str]] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    CHECKS.append((bool(ok), label))
    mark = "PASS" if ok else "FAIL"
    print(f"  [{mark}] {label}" + (f" — {detail}" if detail else ""))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--real", default=str(ROOT / "samples" / "real.mp4"))
    parser.add_argument("--generated", default=str(ROOT / "samples" / "generated.mp4"))
    parser.add_argument("--device", default="auto", help="auto | cpu | cuda")
    parser.add_argument("--sample-fps", type=float, default=5.0)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--high-threshold", type=float, default=0.50)
    parser.add_argument("--low-threshold", type=float, default=0.30)
    parser.add_argument("--no-video", action="store_true", help="skip MP4 rendering")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="%(levelname)-7s %(name)s: %(message)s",
    )

    for path in (args.real, args.generated):
        if not Path(path).exists():
            print(
                f"missing input {path}\n"
                f"Build the smoke-test pair first:  python scripts/prepare_smoke_samples.py\n"
                f"(in Docker: docker compose run --rm recog-mock python scripts/prepare_smoke_samples.py)",
                file=sys.stderr,
            )
            return 2

    print("=" * 72)
    print("1. Model load")
    print("=" * 72)
    started = time.time()
    detector = load_detector(InferenceConfig(device=args.device, batch_size=args.batch_size))
    load_seconds = time.time() - started
    info = detector.resolved_info()
    print(f"  device={info['device']} ({info['device_name']}), dtype={info['dtype']}, load={load_seconds:.1f}s")
    check(info["target_label_id"] is not None, "person class resolved from the checkpoint label map",
          f"id={info['target_label_id']}")
    check(info["raw_score_floor"] == 0.05, "raw score floor is the fixed 0.05")
    check(info.get("model_revision_requested") == PINNED_MODEL_REVISION,
          "model revision is the pinned commit SHA", str(info.get("model_revision_requested")))
    check(info.get("model_revision_loaded") == PINNED_MODEL_REVISION,
          "loaded snapshot is the pinned commit SHA", str(info.get("model_revision_loaded")))
    if args.device.startswith("cuda"):
        check(str(info["device"]).startswith("cuda"), "running on GPU as requested")

    print()
    print("=" * 72)
    print("2. Inference + time correspondence")
    print("=" * 72)
    high = EvalConfig(score_threshold=args.high_threshold, sample_fps=args.sample_fps)
    started = time.time()
    run = prepare_comparison(args.real, args.generated, detector, high)
    infer_seconds = time.time() - started
    n = run.plan.n_samples
    print(f"  {n} samples x 2 streams in {infer_seconds:.1f}s "
          f"({infer_seconds / max(1, n * 2) * 1000:.0f} ms per frame)")
    if not args.quiet:
        print()
        print(alignment_markdown(run.plan))
    check(n > 0, "a non-empty evaluation timebase was built", f"{n} samples at {run.plan.sample_fps:g} fps")
    check(len(run.real.detections) == len(set(run.plan.real_indices)),
          "every sampled real frame is cached exactly once")

    cached_before = len(run.real.detections) + len(run.gen.detections)

    print()
    print("=" * 72)
    print(f"3. Evaluation at threshold {args.high_threshold}")
    print("=" * 72)
    strict = evaluate_comparison(run, high)
    if not args.quiet:
        print(summary_markdown(strict.summary))
        print()
    counts = {}
    for frame in strict.frames:
        counts[frame.status.value] = counts.get(frame.status.value, 0) + 1
    print(f"  status counts: {counts}")
    check(strict.summary.n_samples == n, "every sample was scored")
    check(
        strict.summary.n_evaluable
        == strict.summary.n_both + strict.summary.n_real_only + strict.summary.n_gen_only,
        "evaluable samples equal both + real-only + generated-only",
    )
    check(
        strict.summary.n_samples
        == strict.summary.n_evaluable
        + strict.summary.n_excluded_neither
        + strict.summary.n_excluded_out_of_range,
        "excluded samples are accounted for, not dropped",
    )
    rr = strict.summary.detection_retention_rate
    check(rr is None or 0.0 <= rr <= 1.0, "detection retention rate is in range",
          "n/a" if rr is None else f"{rr:.3f}")
    print(f"  single-target samples: {strict.summary.n_single_target}, "
          f"ambiguous: {strict.summary.n_ambiguous}, IoU=0: {strict.summary.n_single_target_iou_zero}")
    check(strict.summary.n_single_target + strict.summary.n_ambiguous == strict.summary.n_both,
          "both-detected samples split into single-target + ambiguous")
    if strict.summary.n_matched_pairs:
        check(
            0.0 <= strict.summary.stats["iou_mean"] <= 1.0,
            "mean IoU is in range",
            f"{strict.summary.stats['iou_mean']:.3f}",
        )

    print()
    print("=" * 72)
    print(f"4. Re-threshold to {args.low_threshold} — must reuse the cache")
    print("=" * 72)
    low = EvalConfig(score_threshold=args.low_threshold, sample_fps=args.sample_fps)
    started = time.time()
    lenient = evaluate_comparison(run, low)
    rescore_seconds = time.time() - started
    cached_after = len(run.real.detections) + len(run.gen.detections)
    print(f"  re-evaluated {n} samples in {rescore_seconds * 1000:.0f} ms")
    check(cached_after == cached_before, "no new frames were run through the model",
          f"{cached_after} cached before and after")
    check(rescore_seconds < 1.0, "re-thresholding is interactive (< 1 s)", f"{rescore_seconds * 1000:.0f} ms")
    print(f"  detections at {args.high_threshold}: {sum(len(d) for d in strict.real_filtered)} real / "
          f"{sum(len(d) for d in strict.gen_filtered)} generated")
    print(f"  detections at {args.low_threshold}: {sum(len(d) for d in lenient.real_filtered)} real / "
          f"{sum(len(d) for d in lenient.gen_filtered)} generated")
    check(
        sum(len(d) for d in lenient.gen_filtered) >= sum(len(d) for d in strict.gen_filtered),
        "lowering the threshold cannot remove detections",
    )

    print()
    print("=" * 72)
    print("5. Export")
    print("=" * 72)
    started = time.time()
    files, video, messages = export_comparison(run, strict, write_video=not args.no_video)
    print(f"  exported in {time.time() - started:.1f}s")
    for path in files:
        print(f"    {path.name:18s} {path.stat().st_size:>9,d} bytes")
    if video:
        print(f"    {video.name:18s} {video.stat().st_size:>9,d} bytes")
    for message in messages:
        print(f"    note: {message}")

    names = {p.name for p in files}
    check({"frames.csv", "summary.csv", "detections.csv", "manifest.json"} <= names,
          "CSV + manifest exports were written")
    check(all(p.stat().st_size > 0 for p in files), "no export is empty")
    manifest = json.loads((files[0].parent / "manifest.json").read_text(encoding="utf-8"))
    commit = manifest.get("app_git_commit")
    check(bool(commit), "manifest records the app git commit", str(commit))
    check(manifest.get("model_revision") == PINNED_MODEL_REVISION, "manifest records the pinned model SHA")
    if not args.no_video:
        check(video is not None and video.exists() and video.stat().st_size > 0,
              "annotated MP4 was written")

    preview, index = build_comparison_preview(run, strict)
    if preview is not None:
        out = files[0].parent / "preview.png"
        cv2.imwrite(str(out), cv2.cvtColor(preview, cv2.COLOR_RGB2BGR))
        print(f"    preview.png      sample {index}, {preview.shape[1]}x{preview.shape[0]}")
    check(preview is not None, "side-by-side preview rendered")

    print()
    print("=" * 72)
    failed = [label for ok, label in CHECKS if not ok]
    print(f"{len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed")
    if failed:
        print("FAILED:")
        for label in failed:
            print(f"  - {label}")
        return 1
    print("All checks passed.")
    print(f"Artifacts: {files[0].parent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
