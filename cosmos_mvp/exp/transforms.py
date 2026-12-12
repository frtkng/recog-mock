"""Deterministic image variants for the sensitivity experiments.

A variant is a list of operations applied to the *upright* image (EXIF orientation
applied, RGB). Coordinates in operations are normalised to 0..1 of the image as it is
at that step. Every variant carries the affine map from its own pixels back to the
original upright pixels (``orig = var * scale + offset`` per axis), so grounding boxes
on resized or cropped inputs are compared in the original coordinate system.

Blur: ``sigma`` is the standard deviation in pixels of the image at that step
(Pillow's GaussianBlur radius is the standard deviation; MVP2's "blur4" = sigma 4).

These edits only approximate NuRec artefacts; results on them are not results on NuRec.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps, ImageStat

OPS_VERSION = "mvp2.1-transforms/1"


@dataclass
class Variant:
    image: Image.Image
    ops: list[dict]
    scale: tuple[float, float] = (1.0, 1.0)     # original px per variant px
    offset: tuple[float, float] = (0.0, 0.0)    # original px of the variant's (0, 0)
    log: list[dict] = field(default_factory=list)

    def to_original(self, box_px: list[float]) -> list[float]:
        sx, sy = self.scale
        ox, oy = self.offset
        x1, y1, x2, y2 = box_px
        return [round(x1 * sx + ox, 2), round(y1 * sy + oy, 2), round(x2 * sx + ox, 2), round(y2 * sy + oy, 2)]

    def encode(self, fmt: str = "JPEG", quality: int = 95) -> bytes:
        buf = io.BytesIO()
        if fmt.upper() == "PNG":
            self.image.save(buf, format="PNG")
        else:
            self.image.save(buf, format="JPEG", quality=quality)
        return buf.getvalue()

    def describe(self) -> dict:
        return {"ops": self.ops, "ops_version": OPS_VERSION, "size": list(self.image.size),
                "scale_to_original": list(self.scale), "offset_to_original": list(self.offset), "log": self.log}


def load_upright(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as im:
        return ImageOps.exif_transpose(im).convert("RGB")


def _px(box: list[float], size: tuple[int, int]) -> tuple[int, int, int, int]:
    w, h = size
    x1, y1, x2, y2 = box
    return (max(0, round(x1 * w)), max(0, round(y1 * h)), min(w, round(x2 * w)), min(h, round(y2 * h)))


def _ring_median(im: Image.Image, mask: Image.Image, pad: int) -> tuple[int, int, int]:
    """Median colour of a ring of about ``pad`` px around the mask (the local background).

    Works on the mask's bounding box only and dilates with a Gaussian blur + threshold
    (linear time), so it stays fast on 4K images."""
    bbox = mask.getbbox()
    if not bbox:
        return tuple(int(v) for v in ImageStat.Stat(im).median[:3])
    x1, y1, x2, y2 = bbox
    m = 2 * pad + 2
    crop = (max(0, x1 - m), max(0, y1 - m), min(im.width, x2 + m), min(im.height, y2 + m))
    sub_mask = mask.crop(crop)
    grown = sub_mask.filter(ImageFilter.GaussianBlur(pad)).point(lambda v: 255 if v > 4 else 0)
    ring = Image.composite(Image.new("L", sub_mask.size, 0), grown, sub_mask)
    if not ring.getbbox():
        return tuple(int(v) for v in ImageStat.Stat(im.crop(crop)).median[:3])
    return tuple(int(v) for v in ImageStat.Stat(im.crop(crop), ring).median[:3])


def _bright_low_saturation(im: Image.Image, mask: Image.Image, min_value: int, max_saturation: int,
                           grow_px: float = 1.5) -> Image.Image:
    """Restrict a search-region mask to marking-like pixels (bright, little colour), grown by
    a pixel or two to include the anti-aliased edge of the paint."""
    hsv = im.convert("HSV")
    _, sat, val = hsv.split()
    paint = Image.composite(val.point(lambda v: 255 if v >= min_value else 0), Image.new("L", im.size, 0),
                            sat.point(lambda x: 255 if x <= max_saturation else 0))
    sel = Image.composite(paint, Image.new("L", im.size, 0), mask)
    if grow_px > 0:
        sel = sel.filter(ImageFilter.GaussianBlur(grow_px)).point(lambda v: 255 if v > 20 else 0)
        sel = Image.composite(sel, Image.new("L", im.size, 0), mask)
    return sel


def _polygon_mask(size: tuple[int, int], polygons: list[list[list[float]]], dash: dict | None = None) -> Image.Image:
    w, h = size
    mask = Image.new("L", size, 0)
    d = ImageDraw.Draw(mask)
    for poly in polygons:
        d.polygon([(x * w, y * h) for x, y in poly], fill=255)
    if dash:
        # Keep the mask only in periodic bands along y (image rows): broken-line patterns.
        period, duty = int(dash["period_px"]), float(dash["duty"])
        bands = Image.new("L", size, 0)
        bd = ImageDraw.Draw(bands)
        for y0 in range(0, h, period):
            bd.rectangle([0, y0, w, y0 + int(period * duty)], fill=255)
        mask = Image.composite(mask, Image.new("L", size, 0), bands)
    return mask


def apply(image: Image.Image, ops: list[dict]) -> Variant:
    im = image.copy()
    v = Variant(im, list(ops))
    for op in ops:
        kind = op["op"]
        w, h = v.image.size
        if kind == "resize":
            long_side = int(op["long_side"])
            f = long_side / max(w, h)
            if f < 1.0:
                nw, nh = max(1, round(w * f)), max(1, round(h * f))
                v.image = v.image.resize((nw, nh), Image.Resampling.LANCZOS)
                v.scale = (v.scale[0] * w / nw, v.scale[1] * h / nh)
            v.log.append({"op": "resize", "from": [w, h], "to": list(v.image.size)})
        elif kind == "crop":
            x1, y1, x2, y2 = _px(op["box"], (w, h))
            v.image = v.image.crop((x1, y1, x2, y2))
            v.offset = (v.offset[0] + x1 * v.scale[0], v.offset[1] + y1 * v.scale[1])
            v.log.append({"op": "crop", "box_px": [x1, y1, x2, y2]})
        elif kind == "blur":
            sigma = float(op["sigma"])
            if sigma > 0:
                v.image = v.image.filter(ImageFilter.GaussianBlur(sigma))
        elif kind in ("contrast", "saturation", "brightness"):
            enh = {"contrast": ImageEnhance.Contrast, "saturation": ImageEnhance.Color,
                   "brightness": ImageEnhance.Brightness}[kind]
            v.image = enh(v.image).enhance(float(op["factor"]))
        elif kind == "occlude":
            # Cover `frac` of the box area as a strip from one side (default: top).
            x1, y1, x2, y2 = _px(op["box"], (w, h))
            frac = float(op["frac"])
            side = op.get("from", "top")
            if side == "top":
                cut = (x1, y1, x2, y1 + round((y2 - y1) * frac))
            elif side == "left":
                cut = (x1, y1, x1 + round((x2 - x1) * frac), y2)
            else:
                raise ValueError(f"occlude.from must be top or left, got {side}")
            mode = op.get("mode", "fill")
            if frac > 0 and cut[2] > cut[0] and cut[3] > cut[1]:
                mask = Image.new("L", (w, h), 0)
                ImageDraw.Draw(mask).rectangle([cut[0], cut[1], cut[2] - 1, cut[3] - 1], fill=255)
                if mode == "inpaint":
                    # background completion (OpenCV Telea): a more natural removal than a flat patch
                    import cv2
                    import numpy as np
                    arr = cv2.inpaint(np.asarray(v.image)[:, :, ::-1].copy(), np.asarray(mask), int(op.get("radius", 9)),
                                      cv2.INPAINT_TELEA)
                    v.image = Image.fromarray(arr[:, :, ::-1].copy())
                else:
                    colour = (0, 0, 0) if mode == "black" else _ring_median(v.image, mask, max(4, (x2 - x1 + y2 - y1) // 12))
                    v.image.paste(colour, cut)
            v.log.append({"op": "occlude", "covered_px": list(cut), "frac": frac, "mode": mode})
        elif kind == "fade":
            # Blend the marking pixels (polygons, optionally dashed) towards the local road colour.
            mask = _polygon_mask((w, h), op["polygons"], op.get("dash"))
            if op.get("select") == "paint":
                # the polygons are search regions; fade only the marking paint inside them
                mask = _bright_low_saturation(v.image, mask, int(op.get("min_value", 150)), int(op.get("max_saturation", 70)))
            strength = float(op["strength"])
            road = _ring_median(v.image, mask, int(op.get("ring_px", 12)))
            faded = Image.blend(v.image, Image.new("RGB", (w, h), road), strength)
            v.image = Image.composite(faded, v.image, mask)
            v.log.append({"op": "fade", "road_rgb": list(road), "mask_px": int(ImageStat.Stat(mask).sum[0] / 255)})
        elif kind == "paint":
            # Re-colour marking pixels inside polygons (e.g. a white line made yellow), keeping
            # their brightness pattern so wear and texture stay.
            mask = _bright_low_saturation(v.image, _polygon_mask((w, h), op["polygons"], op.get("dash")),
                                          int(op.get("min_value", 150)), int(op.get("max_saturation", 70)))
            grey = v.image.convert("L")
            tint = Image.blend(Image.merge("RGB", [grey, grey, grey]), Image.new("RGB", (w, h), tuple(op["rgb"])),
                               float(op.get("strength", 0.6)))
            v.image = Image.composite(tint, v.image, mask)
            v.log.append({"op": "paint", "pixels": int(ImageStat.Stat(mask).sum[0] / 255)})
        elif kind == "recolor":
            # Re-colour bright, saturated pixels in the box (e.g. a lit lamp) to `rgb`.
            x1, y1, x2, y2 = _px(op["box"], (w, h))
            region = v.image.crop((x1, y1, x2, y2))
            hsv = region.convert("HSV")
            hh, ss, vv = hsv.split()
            sel = Image.eval(ss, lambda s: 255 if s >= int(op.get("min_saturation", 80)) else 0)
            sel = Image.composite(sel, Image.new("L", region.size, 0),
                                  Image.eval(vv, lambda b: 255 if b >= int(op.get("min_value", 120)) else 0))
            target = Image.new("RGB", region.size, tuple(op["rgb"]))
            keep_light = Image.merge("RGB", [vv, vv, vv])
            recol = Image.blend(target, keep_light, 0.25)
            region = Image.composite(recol, region, sel)
            v.image.paste(region, (x1, y1))
            v.log.append({"op": "recolor", "pixels": int(ImageStat.Stat(sel).sum[0] / 255)})
        elif kind == "shift":
            x1, y1, x2, y2 = _px(op["box"], (w, h))
            dx, dy = round(float(op["dx"]) * w), round(float(op["dy"]) * h)
            patch = v.image.crop((x1, y1, x2, y2))
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).rectangle([x1, y1, x2 - 1, y2 - 1], fill=255)
            v.image.paste(_ring_median(v.image, mask, 8), (x1, y1, x2, y2))
            v.image.paste(patch, (x1 + dx, y1 + dy))
            v.log.append({"op": "shift", "box_px": [x1, y1, x2, y2], "d_px": [dx, dy]})
        elif kind == "tint":
            x1, y1, x2, y2 = _px(op["box"], (w, h))
            region = v.image.crop((x1, y1, x2, y2))
            region = Image.blend(region, Image.new("RGB", region.size, tuple(op["rgb"])), float(op.get("alpha", 0.3)))
            v.image.paste(region, (x1, y1))
        elif kind == "reencode":
            buf = io.BytesIO()
            v.image.save(buf, format="JPEG", quality=int(op.get("quality", 95)))
            with Image.open(io.BytesIO(buf.getvalue())) as re:
                v.image = re.convert("RGB")
        else:
            raise ValueError(f"unknown transform op {kind!r}")
    return v


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
