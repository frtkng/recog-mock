"""Image input (PNG / JPEG only) and box drawing (Pillow)."""

from __future__ import annotations

import base64
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from PIL import Image, ImageDraw, ImageFont, ImageOps

#: MPO is a camera JPEG with extra frames (e.g. a preview); its first frame is a normal
#: JPEG and the file is sent as image/jpeg.
ALLOWED_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "MPO": "image/jpeg"}

#: Distinct, colour-blind-friendly box colours (Okabe-Ito), cycled per target.
PALETTE = ["#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#D55E00", "#CC79A7", "#FFFFFF"]


class ImageError(ValueError):
    """The input is not a readable PNG / JPEG still image."""


#: EXIF orientations that swap width and height (90 / 270 degree rotations).
_SWAPPING_ORIENTATIONS = {5, 6, 7, 8}


@dataclass(frozen=True)
class ImageInput:
    """An input image. ``width`` / ``height`` are the *displayed* size, i.e. after the EXIF
    orientation: the NIM was observed to apply it (verification 2026-12-12, docs/mvp2/results.md),
    so grounding coordinates refer to the displayed image. The bytes are sent unchanged."""

    name: str
    data: bytes
    mime: str
    format: str
    width: int
    height: int
    sha256: str
    exif_orientation: int = 1

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height

    def data_url(self) -> str:
        return f"data:{self.mime};base64," + base64.b64encode(self.data).decode("ascii")

    def describe(self) -> dict:
        """Identification for manifests (never the pixels)."""
        stored = (self.height, self.width) if self.exif_orientation in _SWAPPING_ORIENTATIONS else (self.width, self.height)
        return {"name": self.name, "sha256": self.sha256, "format": self.format, "mime": self.mime,
                "width": self.width, "height": self.height, "bytes": len(self.data),
                "exif_orientation": self.exif_orientation, "stored_width": stored[0], "stored_height": stored[1]}


def load_image(path: str | Path | None = None, *, data: bytes | None = None, name: str | None = None) -> ImageInput:
    """Read a PNG or JPEG file (or bytes) as-is: the bytes sent to the model are the file's bytes."""
    if (path is None) == (data is None):
        raise ValueError("give exactly one of path / data")
    if path is not None:
        path = Path(path)
        data = path.read_bytes()
        name = name or path.name
    assert data is not None
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format or ""
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            width, height = im.size
            orientation = int(im.getexif().get(0x0112, 1) or 1)
    except Exception as exc:  # noqa: BLE001 - Pillow raises many types
        raise ImageError(f"not a readable image: {exc}") from exc
    if fmt not in ALLOWED_FORMATS:
        raise ImageError(f"unsupported format {fmt or 'unknown'}: only PNG and JPEG are accepted")
    if orientation in _SWAPPING_ORIENTATIONS:
        width, height = height, width
    return ImageInput(name=name or "image", data=data, mime=ALLOWED_FORMATS[fmt], format=fmt,
                      width=width, height=height, sha256=hashlib.sha256(data).hexdigest(),
                      exif_orientation=orientation)


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # older Pillow
        return ImageFont.load_default()


def draw_boxes(image: ImageInput, boxes: Iterable[tuple[Sequence[float], str, str]], banner: str = "") -> bytes:
    """Draw ``(pixel_box, label, colour)`` items on the image; returns PNG bytes.

    ``banner`` (e.g. "FAKE NIM") is printed across the top so a saved image can never
    be mistaken for a real-model result.
    """
    with Image.open(io.BytesIO(image.data)) as src:
        im = ImageOps.exif_transpose(src).convert("RGB")   # displayed orientation, as the model saw it
    draw = ImageDraw.Draw(im)
    line = max(2, round(min(im.size) / 300))
    font = _font(max(12, round(min(im.size) / 40)))
    for box, label, colour in boxes:
        x1, y1, x2, y2 = (float(v) for v in box)
        draw.rectangle([x1, y1, x2, y2], outline=colour, width=line)
        if label:
            tb = draw.textbbox((0, 0), label, font=font)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            ty = y1 - th - 2 * line if y1 - th - 2 * line >= 0 else y1
            draw.rectangle([x1, ty, x1 + tw + 2 * line, ty + th + 2 * line], fill=colour)
            draw.text((x1 + line, ty + line - tb[1]), label, fill="#000000", font=font)
    if banner:
        # Full-width strips at the top and the bottom, so no viewer overlay can hide both.
        bf = _font(max(14, round(min(im.size) / 25)))
        tb = draw.textbbox((0, 0), banner, font=bf)
        bh = tb[3] - tb[1] + 12
        for y0 in (0, im.height - bh):
            draw.rectangle([0, y0, im.width, y0 + bh], fill="#B00020")
            draw.text((8, y0 + 6 - tb[1]), banner, fill="#FFFFFF", font=bf)
    out = io.BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()
