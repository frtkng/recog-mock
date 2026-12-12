"""Public test images for MVP2 (fetched, never committed) and deliberate degradations.

  python -m cosmos_mvp.samples fetch [--dir samples/mvp2]
      download the pinned Wikimedia Commons photos below, verify SHA-256, write
      ATTRIBUTION.md next to them (licenses require attribution; CC BY-SA files are
      redistributed only as shown, not modified, in this repository)
  python -m cosmos_mvp.samples degrade IMG OUT --blur 3 | --contrast 0.5 | --saturation 0
                                       | --cover x1,y1,x2,y2 [--cover ...] [--partial]
      write a degraded copy (same resolution, so pair geometry stays comparable)

The degradations are for exploring the model's sensitivity, not a formal benchmark.
Object removal is crude: the box is filled with the median colour of a ring around it
(``--partial`` covers only the box's upper half).
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageStat


@dataclass(frozen=True)
class Sample:
    key: str
    file_page: str
    url: str
    sha256: str
    credit: str
    license: str
    license_url: str
    note: str


#: Checked visually on 2026-12-12 (content, no close-up identifiable faces).
SAMPLES = [
    Sample("niigata_road", "https://commons.wikimedia.org/wiki/File:Niigata_Prefectural_Road_35.JPG",
           "https://upload.wikimedia.org/wikipedia/commons/6/6a/Niigata_Prefectural_Road_35.JPG",
           "3949fd5c404e386bb744dd06f845a232aff262ad745eb1462ef1746479adfc59",
           "Altomarina", "CC BY-SA 3.0", "https://creativecommons.org/licenses/by-sa/3.0/",
           "Japanese road, driver's view: lane markings, arrow markings, crosswalk, road signs; no people. 3648x2736"),
    Sample("seattle_street", "https://commons.wikimedia.org/wiki/File:More_Door-Zone_Sharrows,_Seattle.jpg",
           "https://upload.wikimedia.org/wikipedia/commons/5/59/More_Door-Zone_Sharrows%2C_Seattle.jpg",
           "7ddb6210c87c4937c262c50fad7e66d2ed021e1f945afea2a30d923621a8d290",
           "joshua_putnam from Pacific, WA, USA", "CC BY 2.0", "https://creativecommons.org/licenses/by/2.0/",
           "Street from a bicycle: parked cars seen from behind (lamps off), shared-lane markings. 2106x1407"),
    Sample("speed35", "https://commons.wikimedia.org/wiki/File:Speed_35_Sign_(31131310246).jpg",
           "https://upload.wikimedia.org/wikipedia/commons/9/9f/Speed_35_Sign_%2831131310246%29.jpg",
           "24a00cbf88e5e8865796f45d6af43904293362baec92ec6c9aedb4f2643b9a65",
           "formulanone from Huntsville, United States", "CC BY-SA 2.0",
           "https://creativecommons.org/licenses/by-sa/2.0/",
           "Readable 'SPEED 35' sign, no-parking sign, a car ahead, distant traffic light. 2400x1600"),
    Sample("shibuya_crossing", "https://commons.wikimedia.org/wiki/File:Shibuya_Crossing,_Tokyo_(13001951595).jpg",
           "https://upload.wikimedia.org/wikipedia/commons/5/59/Shibuya_Crossing%2C_Tokyo_%2813001951595%29.jpg",
           "486392cb70a6158f8f15c02d6caf72f777ee6cdc5a5f7890394c66ebf775f612",
           "William J Sisti from Morristown, NJ, USA", "CC BY-SA 2.0",
           "https://creativecommons.org/licenses/by-sa/2.0/",
           "Scramble crossing seen from above: many small pedestrians, cars, signals (not a driver's view). 4000x3000"),
    Sample("intersection_night", "https://commons.wikimedia.org/wiki/File:Intersection-at-night.jpg",
           "https://upload.wikimedia.org/wikipedia/commons/c/c5/Intersection-at-night.jpg",
           "1d7e1c040f9ac0edbedfb2dc7f56900b0218509204a72012f2bcbe535249c8d5",
           "些細な日常 (nagahitoyuki.com)", "CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/",
           "Night intersection in Japan, red signals lit, crosswalk. Pixels stored sideways (EXIF orientation); "
           "sent as-is it tests orientation handling. 3840x2160"),
]

#: The official NIM cookbook assets (cosmos-framework, OpenMDW-1.1; Git LFS media URLs),
#: used with the official prompts to reproduce the documented examples.
OFFICIAL = [
    Sample("official_grounding_2d",
           "https://github.com/NVIDIA/cosmos-framework/blob/main/.agents/skills/cookbooks/cosmos3/reasoner/assets/grounding_2d.png",
           "https://media.githubusercontent.com/media/NVIDIA/cosmos-framework/main/.agents/skills/cookbooks/cosmos3/reasoner/assets/grounding_2d.png",
           "1f0559d413fa29170e078a2f5061518fe526d4956a480dba6abe41f05f7bf29a",
           "NVIDIA (cosmos-framework cookbook asset)", "OpenMDW-1.1",
           "https://github.com/NVIDIA/cosmos-framework/blob/main/LICENSE",
           "Forklift carrying a palletised load (case grounding_2d: 'the load as a whole'). 624x416"),
    Sample("official_robot_153",
           "https://github.com/NVIDIA/cosmos-framework/blob/main/.agents/skills/cookbooks/cosmos3/reasoner/assets/robot_153.jpg",
           "https://media.githubusercontent.com/media/NVIDIA/cosmos-framework/main/.agents/skills/cookbooks/cosmos3/reasoner/assets/robot_153.jpg",
           "886e6cfa8a0d6c4d96459cfe79b51c56aff4d63e1c523f8366f1771ea9c2788d",
           "NVIDIA (cosmos-framework cookbook asset)", "OpenMDW-1.1",
           "https://github.com/NVIDIA/cosmos-framework/blob/main/LICENSE",
           "Robot hands over a table (case image_caption: 'Caption the image in detail.'). 1280x720"),
]

USER_AGENT = "recog-mock-samples/1.0"


def _download(opener, url: str, tries: int = 4) -> bytes:
    """Polite download: one file at a time, back off on HTTP 429 (Wikimedia rate limit)."""
    for attempt in range(tries):
        try:
            with opener.open(url, timeout=120) as r:
                data = r.read()
            time.sleep(1.0)
            return data
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == tries - 1:
                raise
            wait = int(exc.headers.get("Retry-After") or 0) or 10 * (attempt + 1)
            time.sleep(min(wait, 60))
    raise RuntimeError("unreachable")


def fetch(dest: Path) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener()
    opener.addheaders = [("User-Agent", USER_AGENT)]
    paths = []
    for s in SAMPLES + OFFICIAL:
        suffix = Path(s.url).suffix.lower()
        path = dest / f"{s.key}{suffix}"
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == s.sha256:
            paths.append(path)
            continue
        data = _download(opener, s.url)
        digest = hashlib.sha256(data).hexdigest()
        if digest != s.sha256:
            raise SystemExit(f"{s.key}: SHA-256 {digest} != pinned {s.sha256}; not saved")
        path.write_bytes(data)
        paths.append(path)
    lines = ["# MVP2 test images (Wikimedia Commons; official cookbook assets)", "",
             "Downloaded by `python -m cosmos_mvp.samples fetch`; SHA-256 verified; not modified.", ""]
    for s in SAMPLES + OFFICIAL:
        lines += [f"## {s.key}", f"* Source: {s.file_page}", f"* Credit: {s.credit}",
                  f"* License: {s.license} ({s.license_url})", f"* SHA-256: `{s.sha256}`", f"* {s.note}", ""]
    (dest / "ATTRIBUTION.md").write_text("\n".join(lines), encoding="utf-8")
    return paths


def _ring_median(im: Image.Image, box: tuple[int, int, int, int]) -> tuple[int, ...]:
    x1, y1, x2, y2 = box
    pad = max(4, (x2 - x1 + y2 - y1) // 10)
    outer = im.crop((max(0, x1 - pad), max(0, y1 - pad), min(im.width, x2 + pad), min(im.height, y2 + pad)))
    mask = Image.new("L", outer.size, 255)
    mask.paste(0, (x1 - max(0, x1 - pad), y1 - max(0, y1 - pad), x2 - max(0, x1 - pad), y2 - max(0, y1 - pad)))
    return tuple(int(v) for v in ImageStat.Stat(outer, mask).median)


def degrade(src: Path, out: Path, blur: float = 0.0, contrast: float = 1.0, saturation: float = 1.0,
            covers: list[tuple[int, int, int, int]] | None = None, partial: bool = False) -> Path:
    with Image.open(src) as im0:
        im = im0.convert("RGB")
    for box in covers or []:
        x1, y1, x2, y2 = box
        if partial:
            y2 = y1 + (y2 - y1) // 2
        im.paste(_ring_median(im, (x1, y1, x2, y2)), (x1, y1, x2, y2))
    if blur > 0:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    if contrast != 1.0:
        im = ImageEnhance.Contrast(im).enhance(contrast)
    if saturation != 1.0:
        im = ImageEnhance.Color(im).enhance(saturation)
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out, format="PNG" if out.suffix.lower() == ".png" else "JPEG", quality=95)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m cosmos_mvp.samples", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--dir", default="samples/mvp2")
    d = sub.add_parser("degrade")
    d.add_argument("src")
    d.add_argument("out")
    d.add_argument("--blur", type=float, default=0.0, help="Gaussian blur radius (px)")
    d.add_argument("--contrast", type=float, default=1.0)
    d.add_argument("--saturation", type=float, default=1.0, help="0 = greyscale")
    d.add_argument("--cover", action="append", default=[], help="x1,y1,x2,y2 in pixels (repeatable)")
    d.add_argument("--partial", action="store_true", help="cover only the upper half of each box")
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        for p in fetch(Path(a.dir)):
            print(p)
        return 0
    covers = [tuple(int(float(v)) for v in c.split(",")) for c in a.cover]
    print(degrade(Path(a.src), Path(a.out), a.blur, a.contrast, a.saturation, covers, a.partial))
    return 0


if __name__ == "__main__":
    sys.exit(main())
