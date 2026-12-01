#!/usr/bin/env python3
"""Build a synthetic "real vs generated" video pair for smoke-testing the app.

A source photo containing a person is panned across to fake camera motion. The
"generated" counterpart gets the same pan plus the kind of degradation a neural
re-render introduces: a small drifting geometric offset, softening, a tone
shift and sensor noise. A configurable window gets heavy degradation so the
detector loses the person there, which exercises the "missed in generated"
branch of the evaluator.

    python scripts/make_sample_videos.py --image person.jpg --outdir samples

Needs no GPU and no model.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np


def pan_frame(image: np.ndarray, t: float, out_size: tuple[int, int], zoom: float = 0.65) -> np.ndarray:
    """Crop a moving window out of ``image`` and resize it to ``out_size``."""
    height, width = image.shape[:2]
    crop_w = int(width * zoom)
    crop_h = int(height * zoom)
    max_x = max(0, width - crop_w)
    max_y = max(0, height - crop_h)
    x = int(round(max_x * t))
    y = int(round(max_y * (0.5 + 0.5 * np.sin(t * np.pi * 2)) if max_y else 0))
    crop = image[y : y + crop_h, x : x + crop_w]
    return cv2.resize(crop, out_size, interpolation=cv2.INTER_AREA)


def degrade(
    frame: np.ndarray,
    t: float,
    rng: np.random.Generator,
    *,
    heavy: bool = False,
    shift_px: float = 4.0,
) -> np.ndarray:
    """Apply NuRec-like render error to a frame."""
    height, width = frame.shape[:2]

    # Drifting sub-pixel geometric offset: the thing IoU is meant to catch.
    dx = shift_px * np.sin(t * np.pi * 3)
    dy = shift_px * 0.5 * np.cos(t * np.pi * 2)
    matrix = np.float32([[1, 0, dx], [0, 1, dy]])
    out = cv2.warpAffine(frame, matrix, (width, height), borderMode=cv2.BORDER_REFLECT)

    if heavy:
        # Tuned so RT-DETRv2-L scores the person around 0.4: below the default
        # 0.5 UI threshold (so the sample shows a "missed in generated" stretch)
        # but above the fixed 0.05 raw floor, so lowering the slider brings the
        # detection back from cache without re-running inference.
        out = cv2.GaussianBlur(out, (0, 0), 18.0)
        out = cv2.convertScaleAbs(out, alpha=0.28, beta=-60)
        out = np.clip(out.astype(np.int16) + rng.normal(0, 30, out.shape).astype(np.int16), 0, 255).astype(np.uint8)
        return out

    out = cv2.GaussianBlur(out, (0, 0), 1.1)
    out = cv2.convertScaleAbs(out, alpha=1.06, beta=-6)
    out = np.clip(out.astype(np.int16) + rng.normal(0, 4, out.shape).astype(np.int16), 0, 255).astype(np.uint8)
    return out


def write_video(path: Path, frames: list[np.ndarray], fps: float) -> None:
    height, width = frames[0].shape[:2]
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    if not writer.isOpened():
        raise RuntimeError(f"could not open a writer for {path}")
    try:
        for frame in frames:
            writer.write(frame)
    finally:
        writer.release()
    print(f"wrote {path}  ({len(frames)} frames, {fps} fps, {width}x{height})")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", required=True, help="source photo containing a person")
    parser.add_argument("--outdir", default="samples")
    parser.add_argument("--frames", type=int, default=60)
    parser.add_argument("--fps", type=float, default=20.0)
    parser.add_argument("--gen-fps", type=float, default=None,
                        help="frame rate for the generated clip (default: same as --fps; "
                             "set it differently to exercise the time-alignment warnings)")
    parser.add_argument("--gen-frames", type=int, default=None, help="frame count for the generated clip")
    parser.add_argument("--width", type=int, default=960)
    parser.add_argument("--height", type=int, default=540)
    parser.add_argument("--shift-px", type=float, default=4.0)
    parser.add_argument("--dropout-start", type=float, default=0.55,
                        help="fraction of the clip where heavy degradation starts")
    parser.add_argument("--dropout-end", type=float, default=0.75,
                        help="fraction of the clip where heavy degradation ends")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    source = cv2.imread(args.image, cv2.IMREAD_COLOR)
    if source is None:
        raise SystemExit(f"could not read {args.image}")

    out_size = (args.width, args.height)
    outdir = Path(args.outdir)
    rng = np.random.default_rng(args.seed)

    real_frames = [
        pan_frame(source, i / max(1, args.frames - 1), out_size) for i in range(args.frames)
    ]
    write_video(outdir / "real.mp4", real_frames, args.fps)

    gen_count = args.gen_frames or args.frames
    gen_frames = []
    for i in range(gen_count):
        t = i / max(1, gen_count - 1)
        base = pan_frame(source, t, out_size)
        heavy = args.dropout_start <= t <= args.dropout_end
        gen_frames.append(degrade(base, t, rng, heavy=heavy, shift_px=args.shift_px))
    write_video(outdir / "generated.mp4", gen_frames, args.gen_fps or args.fps)

    print(
        f"\nheavy-degradation window: t in [{args.dropout_start:.2f}, {args.dropout_end:.2f}] "
        f"of the generated clip — the detector is expected to lose the person there."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
