"""Geometric / scalar agreement metrics between two sets of detections.

Pure module -- stdlib + dataclasses only. No torch, no OpenCV, no Gradio.
This is the layer the pytest suite targets.

Conventions used throughout the project:

* A box is ``(x1, y1, x2, y2)`` in **pixel** coordinates of its own frame,
  with ``x1 <= x2`` and ``y1 <= y2``.
* ``conf_diff`` is signed as **generated minus real**: positive means the
  detector was more confident on the NuRec-generated frame.
* ``center_dx``/``center_dy`` are likewise **generated minus real**.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import hypot
from typing import Iterable, Sequence

Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Detection:
    """One detected instance in one frame."""

    box: Box
    score: float
    label: str = "person"

    @property
    def width(self) -> float:
        return max(0.0, self.box[2] - self.box[0])

    @property
    def height(self) -> float:
        return max(0.0, self.box[3] - self.box[1])

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def center(self) -> tuple[float, float]:
        return box_center(self.box)


# --------------------------------------------------------------------------
# Box geometry
# --------------------------------------------------------------------------

def box_area(box: Box) -> float:
    """Area of a box; 0.0 for degenerate/inverted boxes."""
    x1, y1, x2, y2 = box
    return max(0.0, x2 - x1) * max(0.0, y2 - y1)


def box_center(box: Box) -> tuple[float, float]:
    x1, y1, x2, y2 = box
    return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)


def intersection_area(a: Box, b: Box) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    return max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)


def iou(a: Box, b: Box) -> float:
    """Intersection-over-union, clamped to [0, 1]. 0.0 if either box is empty."""
    inter = intersection_area(a, b)
    if inter <= 0.0:
        return 0.0
    union = box_area(a) + box_area(b) - inter
    if union <= 0.0:
        return 0.0
    return min(1.0, max(0.0, inter / union))


def center_delta(real: Box, gen: Box) -> tuple[float, float]:
    """(dx, dy) of box centres, generated minus real, in pixels."""
    rcx, rcy = box_center(real)
    gcx, gcy = box_center(gen)
    return (gcx - rcx, gcy - rcy)


def center_distance(real: Box, gen: Box) -> float:
    """Euclidean distance between box centres, in pixels."""
    dx, dy = center_delta(real, gen)
    return hypot(dx, dy)


def normalize_by_diagonal(value: float, width: float, height: float) -> float | None:
    """Scale a pixel distance by the frame diagonal.

    Needed whenever the real and generated streams differ in resolution: raw
    pixel distances are not comparable across resolutions, normalised ones are.
    Returns None when the frame size is unknown/degenerate.
    """
    diag = hypot(max(0.0, width), max(0.0, height))
    if diag <= 0.0:
        return None
    return value / diag


# --------------------------------------------------------------------------
# Pair metrics
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class PairMetrics:
    """All scalar agreement figures for one matched real/generated pair."""

    iou: float
    center_dx: float
    center_dy: float
    center_distance: float
    center_distance_norm: float | None
    conf_real: float
    conf_gen: float
    conf_diff: float          # generated - real (signed)
    conf_abs_diff: float
    area_real: float
    area_gen: float
    area_ratio: float | None  # generated / real
    box_real: Box
    box_gen: Box

    def as_dict(self) -> dict[str, float | None]:
        return {
            "iou": self.iou,
            "center_dx": self.center_dx,
            "center_dy": self.center_dy,
            "center_distance": self.center_distance,
            "center_distance_norm": self.center_distance_norm,
            "conf_real": self.conf_real,
            "conf_gen": self.conf_gen,
            "conf_diff": self.conf_diff,
            "conf_abs_diff": self.conf_abs_diff,
            "area_real": self.area_real,
            "area_gen": self.area_gen,
            "area_ratio": self.area_ratio,
        }


def pair_metrics(
    real: Detection,
    gen: Detection,
    *,
    frame_size: tuple[float, float] | None = None,
) -> PairMetrics:
    """Compute every agreement figure for one real/generated detection pair.

    ``frame_size`` is ``(width, height)`` of the reference (real) frame and is
    used only for the normalised centre distance.
    """
    dx, dy = center_delta(real.box, gen.box)
    dist = hypot(dx, dy)
    norm = None
    if frame_size is not None:
        norm = normalize_by_diagonal(dist, frame_size[0], frame_size[1])
    area_real = real.area
    area_gen = gen.area
    return PairMetrics(
        iou=iou(real.box, gen.box),
        center_dx=dx,
        center_dy=dy,
        center_distance=dist,
        center_distance_norm=norm,
        conf_real=real.score,
        conf_gen=gen.score,
        conf_diff=gen.score - real.score,
        conf_abs_diff=abs(gen.score - real.score),
        area_real=area_real,
        area_gen=area_gen,
        area_ratio=(area_gen / area_real) if area_real > 0 else None,
        box_real=real.box,
        box_gen=gen.box,
    )


# --------------------------------------------------------------------------
# Matching
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Match:
    real_index: int
    gen_index: int
    iou: float


@dataclass(frozen=True)
class MatchResult:
    matches: tuple[Match, ...] = ()
    unmatched_real: tuple[int, ...] = ()
    unmatched_gen: tuple[int, ...] = ()

    @property
    def n_matched(self) -> int:
        return len(self.matches)


def match_detections(
    real: Sequence[Detection],
    gen: Sequence[Detection],
    iou_threshold: float = 0.30,
) -> MatchResult:
    """One-to-one greedy matching of real to generated detections by IoU.

    Pairs are consumed in descending IoU order; ties break on (real index,
    generated index) so the result is fully deterministic. A pair is only ever
    eligible when it has **positive overlap** -- an ``iou_threshold`` of 0 still
    will not marry two boxes that do not touch (that would be nearest-centre
    matching, which is a different question).
    """
    candidates = [
        (iou(r.box, g.box), ri, gi)
        for ri, r in enumerate(real)
        for gi, g in enumerate(gen)
    ]
    eligible = [c for c in candidates if c[0] > 0.0 and c[0] >= iou_threshold]
    eligible.sort(key=lambda c: (-c[0], c[1], c[2]))

    used_real: set[int] = set()
    used_gen: set[int] = set()
    matches: list[Match] = []
    for score, ri, gi in eligible:
        if ri in used_real or gi in used_gen:
            continue
        used_real.add(ri)
        used_gen.add(gi)
        matches.append(Match(real_index=ri, gen_index=gi, iou=score))

    matches.sort(key=lambda m: (m.real_index, m.gen_index))
    return MatchResult(
        matches=tuple(matches),
        unmatched_real=tuple(i for i in range(len(real)) if i not in used_real),
        unmatched_gen=tuple(i for i in range(len(gen)) if i not in used_gen),
    )


def filter_detections(
    detections: Iterable[Detection],
    *,
    score_threshold: float,
    label: str | None = None,
) -> list[Detection]:
    """Apply the user-facing confidence threshold (and optional class filter).

    Sorted by descending score so index 0 is always the primary instance.
    """
    out = [
        d
        for d in detections
        if d.score >= score_threshold and (label is None or d.label == label)
    ]
    out.sort(key=lambda d: (-d.score, d.box))
    return out
