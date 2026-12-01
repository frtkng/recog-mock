#!/usr/bin/env python3
"""Prepare the input pair that ``scripts/smoke_test.py`` expects.

Produces ``<outdir>/real.mp4`` and ``<outdir>/generated.mp4`` (default
``samples/``) from one photo containing a single person, via
``scripts/make_sample_videos.py``.

Source photo, in order of preference:

1. ``--image PATH`` -- a local photo (use this in a closed network, or with an
   in-house image approved for testing);
2. otherwise the pinned public image below is downloaded **once** and its
   SHA-256 is verified, so every environment builds byte-identical inputs.

The pinned image is COCO val2017 #785 (one skier). It is fetched at prepare
time only, is never committed (``samples/`` is git-ignored) and is never baked
into the Docker image. Check its Flickr licence terms before using it for
anything other than this local smoke test.

    python scripts/prepare_smoke_samples.py                     # download + build
    python scripts/prepare_smoke_samples.py --image me.jpg      # local photo
    python scripts/prepare_smoke_samples.py --check             # verify only

Inside the container (samples/ bind-mounted read-write):

    docker compose run --rm recog-mock python scripts/prepare_smoke_samples.py
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PINNED_IMAGE_URL = "http://images.cocodataset.org/val2017/000000000785.jpg"
PINNED_IMAGE_SHA256 = "83981537a7baeafbeb9c8cb67b3484dc26433f574b3685d021fa537e277e4726"
PINNED_IMAGE_NAME = "coco_val2017_000000000785.jpg"

#: Generator settings recorded here so the smoke-test inputs are reproducible.
GENERATOR_ARGS = ("--frames", "60", "--fps", "20", "--width", "960", "--height", "540", "--seed", "0")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch_pinned_image(dest: Path, *, url: str = PINNED_IMAGE_URL,
                       expected_sha256: str = PINNED_IMAGE_SHA256, timeout: float = 60.0) -> Path:
    """Download (if needed) and verify the pinned source photo."""
    if dest.exists() and sha256_of(dest) == expected_sha256:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"downloading {url}")
    with urllib.request.urlopen(url, timeout=timeout) as response, open(tmp, "wb") as fh:  # noqa: S310
        shutil.copyfileobj(response, fh)
    actual = sha256_of(tmp)
    if actual != expected_sha256:
        tmp.unlink(missing_ok=True)
        raise SystemExit(
            f"SHA-256 mismatch for {url}\n  expected {expected_sha256}\n  got      {actual}\n"
            f"Refusing to build smoke-test inputs from an unverified file. "
            f"Use --image with an approved local photo instead."
        )
    tmp.replace(dest)
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", help="local source photo with one person (skips the download)")
    parser.add_argument("--outdir", default=str(ROOT / "samples"))
    parser.add_argument("--check", action="store_true",
                        help="only report whether the smoke-test inputs exist; exit 1 if not")
    args = parser.parse_args(argv)

    outdir = Path(args.outdir)
    real, gen = outdir / "real.mp4", outdir / "generated.mp4"

    if args.check:
        ok = real.is_file() and gen.is_file() and real.stat().st_size > 0 and gen.stat().st_size > 0
        print(("OK" if ok else "MISSING") + f": {real} / {gen}")
        return 0 if ok else 1

    if args.image:
        source = Path(args.image)
        if not source.is_file():
            raise SystemExit(f"--image {source} does not exist")
    else:
        source = fetch_pinned_image(outdir / "source" / PINNED_IMAGE_NAME)
    print(f"source photo: {source} (sha256 {sha256_of(source)})")

    cmd = [
        sys.executable, str(ROOT / "scripts" / "make_sample_videos.py"),
        "--image", str(source), "--outdir", str(outdir), *GENERATOR_ARGS,
    ]
    subprocess.run(cmd, check=True)
    print(f"\nready: {real}\n       {gen}\nnext:  python scripts/smoke_test.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
