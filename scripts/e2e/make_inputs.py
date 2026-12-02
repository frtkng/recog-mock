#!/usr/bin/env python3
"""Build the browser-E2E / performance inputs from one pinned public photo.

Everything is derived deterministically from COCO val2017 #785 (CC BY 2.0, see
``SOURCES`` below), which ``scripts/prepare_smoke_samples.py`` already pins by
SHA-256, so no other external data is used:

=====================  ==============================================================
file                   content
=====================  ==============================================================
still_real.jpg         the photo as-is (640x425, one person)
still_gen.jpg          blurred + contrast-shifted copy, same resolution
still_gen_half.jpg     the processed copy at half resolution (resolution guard)
still_multi.jpg        the photo beside its mirror image (two people; ambiguous case)
clip_real.mp4          3 s, 960x540, 20 fps pan (= smoke-test sample)
clip_gen.mp4           matching "generated" clip with a heavy-degradation window
perf_real.mp4          20 s, 1920x1080, 30 fps pan (performance check)
perf_gen.mp4           matching "generated" clip
=====================  ==============================================================

Videos are written as H.264 (yuv420p, +faststart) when ``ffmpeg`` is on PATH --
as in the Docker image -- so file sizes resemble camera output; otherwise the
mp4v files from OpenCV are kept and a warning is printed. ``inputs.json`` lists
each file with its SHA-256, size and generation parameters.

    docker compose run --rm -T recog-mock python scripts/e2e/make_inputs.py --outdir samples/e2e
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from prepare_smoke_samples import PINNED_IMAGE_NAME, fetch_pinned_image  # noqa: E402

SOURCES = {
    "image": "COCO val2017 #785 (images.cocodataset.org/val2017/000000000785.jpg)",
    "flickr_photo_id": "6795644157",
    "license": "CC BY 2.0 (https://creativecommons.org/licenses/by/2.0/) per COCO instances_val2017.json",
    "modifications": "blur, contrast shift, resize, mirroring, synthetic camera pan, noise/degradation",
}

CLIPS = {
    # name: (frames, fps, width, height)
    "clip": (60, 20.0, 960, 540),
    "perf": (600, 30.0, 1920, 1080),
}


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def to_h264(src: Path, dst: Path) -> bool:
    if not shutil.which("ffmpeg"):
        shutil.move(str(src), dst)
        return False
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(dst)],
        check=True,
    )
    src.unlink()
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--outdir", default=str(ROOT / "samples" / "e2e"))
    parser.add_argument("--skip-perf", action="store_true", help="omit the 20 s 1080p pair")
    args = parser.parse_args(argv)
    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)

    photo = fetch_pinned_image(ROOT / "samples" / "source" / PINNED_IMAGE_NAME)
    img = cv2.imread(str(photo))
    gen = cv2.convertScaleAbs(cv2.GaussianBlur(img, (7, 7), 0), alpha=0.85, beta=12)
    shutil.copyfile(photo, out / "still_real.jpg")
    cv2.imwrite(str(out / "still_gen.jpg"), gen, [cv2.IMWRITE_JPEG_QUALITY, 92])
    cv2.imwrite(str(out / "still_gen_half.jpg"),
                cv2.resize(gen, (img.shape[1] // 2, img.shape[0] // 2), interpolation=cv2.INTER_AREA),
                [cv2.IMWRITE_JPEG_QUALITY, 92])
    cv2.imwrite(str(out / "still_multi.jpg"), np.hstack([img, cv2.flip(img, 1)]), [cv2.IMWRITE_JPEG_QUALITY, 92])

    h264 = True
    for name, (frames, fps, w, h) in CLIPS.items():
        if name == "perf" and args.skip_perf:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "make_sample_videos.py"), "--image", str(photo),
                 "--outdir", tmp, "--frames", str(frames), "--fps", str(fps),
                 "--width", str(w), "--height", str(h), "--seed", "0"],
                check=True, stdout=subprocess.DEVNULL,
            )
            h264 &= to_h264(Path(tmp) / "real.mp4", out / f"{name}_real.mp4")
            h264 &= to_h264(Path(tmp) / "generated.mp4", out / f"{name}_gen.mp4")
    if not h264:
        print("warning: ffmpeg not found; videos left as mp4v (large, not browser-playable)", file=sys.stderr)

    files = sorted(p for p in out.iterdir() if p.suffix in {".jpg", ".mp4"})
    manifest = {
        "source": SOURCES,
        "source_sha256": sha256_of(photo),
        "clips": {k: dict(zip(("frames", "fps", "width", "height"), v)) for k, v in CLIPS.items()},
        "video_codec": "h264 (libx264 crf 23, yuv420p)" if h264 else "mp4v (OpenCV)",
        "files": {p.name: {"bytes": p.stat().st_size, "sha256": sha256_of(p)} for p in files},
    }
    (out / "inputs.json").write_text(json.dumps(manifest, indent=2) + "\n")
    for p in files:
        print(f"{p.name:22s} {p.stat().st_size:>12,d} B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
