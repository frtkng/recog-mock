"""Real-vs-generated comparison of grounding results (pure Python).

Follows the MVP1 rules (README section 3), reusing ``app.metrics`` unchanged:
* no Ground Truth: outcomes are both / real_only / gen_only / neither, never "miss"
  or "false-positive" rates; errors and unparseable answers are excluded and counted;
* geometry (IoU, centre offset) only for images of identical resolution -- never
  rescaled or normalized to look comparable;
* single target: exactly one valid box on each side -> IoU (0 included) and centre
  offset regardless of any threshold; two or more on either side -> ``ambiguous``;
* signs are generated minus real.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from app.metrics import center_delta, center_distance, iou

#: Statuses that count as a valid "nothing found" / "found" answer.
DETECTED = {"detected"}
NOT_DETECTED = {"none_detected", "absent_answer"}


@dataclass
class TargetComparison:
    target: str
    real_status: str
    gen_status: str
    real_count: int | None
    gen_count: int | None
    outcome: str                 # both | real_only | gen_only | neither | excluded
    excluded_reason: str | None
    geometry: str                # computed | resolution_mismatch | ambiguous | not_applicable
    iou: float | None = None
    center_dx_px: float | None = None
    center_dy_px: float | None = None
    center_distance_px: float | None = None
    area_ratio: float | None = None   # generated / real

    def to_dict(self) -> dict:
        return asdict(self)


def _count(status: str, n_valid: int) -> int | None:
    if status in DETECTED:
        return n_valid
    if status in NOT_DETECTED:
        return 0
    return None   # error / unable / parse error: unknown


def compare_target(target: str, real_status: str, real_boxes: list, gen_status: str, gen_boxes: list,
                   real_size: tuple[int, int], gen_size: tuple[int, int]) -> TargetComparison:
    """``*_boxes``: pixel boxes [x1, y1, x2, y2] of the valid boxes only."""
    rc, gc = _count(real_status, len(real_boxes)), _count(gen_status, len(gen_boxes))
    if rc is None or gc is None:
        side = "real" if rc is None else "generated"
        bad = real_status if rc is None else gen_status
        return TargetComparison(target, real_status, gen_status, rc, gc, "excluded",
                                f"{side}: {bad}", "not_applicable")
    outcome = {(True, True): "both", (True, False): "real_only",
               (False, True): "gen_only", (False, False): "neither"}[(rc > 0, gc > 0)]
    comp = TargetComparison(target, real_status, gen_status, rc, gc, outcome, None, "not_applicable")
    if outcome != "both":
        return comp
    if tuple(real_size) != tuple(gen_size):
        comp.geometry = "resolution_mismatch"
        return comp
    if rc != 1 or gc != 1:
        comp.geometry = "ambiguous"
        return comp
    r, g = tuple(real_boxes[0]), tuple(gen_boxes[0])
    comp.geometry = "computed"
    comp.iou = round(iou(r, g), 4)
    dx, dy = center_delta(r, g)
    comp.center_dx_px, comp.center_dy_px = round(dx, 2), round(dy, 2)
    comp.center_distance_px = round(center_distance(r, g), 2)
    ra = max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])
    ga = max(0.0, g[2] - g[0]) * max(0.0, g[3] - g[1])
    comp.area_ratio = round(ga / ra, 4) if ra > 0 else None
    return comp


def summarize(comparisons: list[TargetComparison]) -> dict:
    """Counts per outcome; excluded items are counted, never dropped silently."""
    counts = {k: 0 for k in ("both", "real_only", "gen_only", "neither", "excluded")}
    for c in comparisons:
        counts[c.outcome] += 1
    return counts
