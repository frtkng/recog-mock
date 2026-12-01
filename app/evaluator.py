"""Frame-pair and sequence-level evaluation of real vs. generated detections.

Pure module -- stdlib only. No torch, no OpenCV, no Gradio.

The central modelling decision is the five-way frame status. "Neither side
detected anything" is *not* agreement evidence: a long stretch of empty frames
would otherwise inflate any agreement rate towards 100%. Such frames are
tagged ``NEITHER`` and held out of every rate and every average, but they are
still counted and reported so the exclusion is visible rather than silent.

Two further rules, both added in the first review round:

* **Single Target Mode.** When each stream has exactly one person detection,
  IoU / centre offset / confidence difference are computed *without* the IoU
  match gate, and an IoU of 0 is a real data point. Frames where either side
  has more than one detection are tagged ``ambiguous`` and kept apart.
* **Geometry is only compared on identical rasters.** When the real and the
  generated frame differ in resolution, no IoU, centre or matching figure is
  produced at all -- detection presence and confidence are still compared.

There is no ground truth here. ``real_only`` / ``gen_only`` describe a
disagreement between two detector outputs; they are **not** miss or
false-positive rates of either stream.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from statistics import fmean, median
from typing import Any, Sequence

from .metrics import (
    Detection,
    PairMetrics,
    SingleTargetMetrics,
    match_detections,
    pair_metrics,
    single_target_metrics,
)


class DetectionStatus(str, Enum):
    """Per-frame detection outcome."""

    BOTH = "both"                   # both streams detected >=1 person
    REAL_ONLY = "real_only"         # detected in real only (no ground truth: not a "miss")
    GEN_ONLY = "gen_only"           # detected in generated only (not a "false positive")
    NEITHER = "neither"             # excluded from evaluation
    OUT_OF_RANGE = "out_of_range"   # no counterpart frame at this timestamp


#: Statuses that carry no agreement information and are held out of all stats.
EXCLUDED_STATUSES = frozenset({DetectionStatus.NEITHER, DetectionStatus.OUT_OF_RANGE})


class TargetCase(str, Enum):
    """How many target instances each stream had, for Single Target Mode."""

    SINGLE = "single"               # exactly one detection in each stream
    AMBIGUOUS = "ambiguous"         # both detected, but at least one side has >1
    NOT_APPLICABLE = "n/a"          # not a both-detected frame


@dataclass(frozen=True)
class FrameEvaluation:
    """Evaluation of one timestamp on the common timebase."""

    sample_index: int
    timestamp_sec: float
    status: DetectionStatus
    evaluable: bool
    exclusion_reason: str | None = None

    real_frame_index: int | None = None
    gen_frame_index: int | None = None

    n_real: int = 0
    n_gen: int = 0
    count_agrees: bool | None = None

    n_matched: int = 0
    n_unmatched_real: int = 0
    n_unmatched_gen: int = 0

    #: Highest-confidence matched pair; None unless at least one pair matched.
    primary: PairMetrics | None = None
    pairs: tuple[PairMetrics, ...] = ()

    mean_iou: float | None = None
    max_iou: float | None = None

    top_conf_real: float | None = None
    top_conf_gen: float | None = None

    #: True when both detected but no pair cleared the IoU threshold, i.e. the
    #: streams agree that someone is there but disagree about where.
    detected_but_unmatched: bool = False

    #: False when the two frames differ in resolution: no IoU / centre /
    #: matching figure exists for this frame then.
    geometry_comparable: bool = True

    #: Single Target Mode classification and figures (see module docstring).
    target_case: TargetCase = TargetCase.NOT_APPLICABLE
    single_target: SingleTargetMetrics | None = None

    @property
    def localization_comparable(self) -> bool:
        """Whether IoU / centre / confidence deltas exist for this frame."""
        return self.primary is not None


def evaluate_frame_pair(
    real: Sequence[Detection],
    gen: Sequence[Detection],
    *,
    sample_index: int = 0,
    timestamp_sec: float = 0.0,
    iou_threshold: float = 0.30,
    frame_size: tuple[float, float] | None = None,
    real_frame_index: int | None = None,
    gen_frame_index: int | None = None,
    out_of_range: bool = False,
    geometry_comparable: bool = True,
) -> FrameEvaluation:
    """Compare the detections of one real frame against one generated frame.

    ``real``/``gen`` must already be threshold-filtered (see
    :func:`app.metrics.filter_detections`).

    ``geometry_comparable=False`` (resolutions differ) suppresses IoU matching
    and every geometric figure; presence and confidence are still compared.
    """
    if out_of_range:
        return FrameEvaluation(
            sample_index=sample_index,
            timestamp_sec=timestamp_sec,
            status=DetectionStatus.OUT_OF_RANGE,
            evaluable=False,
            exclusion_reason="no counterpart frame at this timestamp",
            real_frame_index=real_frame_index,
            gen_frame_index=gen_frame_index,
            n_real=len(real),
            n_gen=len(gen),
            geometry_comparable=geometry_comparable,
        )

    n_real, n_gen = len(real), len(gen)

    if n_real == 0 and n_gen == 0:
        return FrameEvaluation(
            sample_index=sample_index,
            timestamp_sec=timestamp_sec,
            status=DetectionStatus.NEITHER,
            evaluable=False,
            exclusion_reason="neither stream detected a person (excluded by design)",
            real_frame_index=real_frame_index,
            gen_frame_index=gen_frame_index,
            n_real=0,
            n_gen=0,
            count_agrees=True,
            geometry_comparable=geometry_comparable,
        )

    if n_real > 0 and n_gen == 0:
        status = DetectionStatus.REAL_ONLY
    elif n_real == 0 and n_gen > 0:
        status = DetectionStatus.GEN_ONLY
    else:
        status = DetectionStatus.BOTH

    if geometry_comparable:
        result = match_detections(real, gen, iou_threshold=iou_threshold)
        pairs = tuple(
            pair_metrics(real[m.real_index], gen[m.gen_index], frame_size=frame_size)
            for m in result.matches
        )
        n_unmatched_real, n_unmatched_gen = len(result.unmatched_real), len(result.unmatched_gen)
    else:
        # Boxes from different rasters are never overlapped or rescaled.
        result = None
        pairs = ()
        n_unmatched_real, n_unmatched_gen = 0, 0

    target_case = TargetCase.NOT_APPLICABLE
    single: SingleTargetMetrics | None = None
    if status is DetectionStatus.BOTH:
        if n_real == 1 and n_gen == 1:
            target_case = TargetCase.SINGLE
            single = single_target_metrics(
                real[0], gen[0], frame_size=frame_size, geometry_comparable=geometry_comparable
            )
        else:
            target_case = TargetCase.AMBIGUOUS
    # Primary pair = the one involving the highest-confidence real detection.
    primary = None
    if pairs:
        primary = max(pairs, key=lambda p: (p.conf_real, p.iou))

    ious = [p.iou for p in pairs]
    return FrameEvaluation(
        sample_index=sample_index,
        timestamp_sec=timestamp_sec,
        status=status,
        evaluable=True,
        real_frame_index=real_frame_index,
        gen_frame_index=gen_frame_index,
        n_real=n_real,
        n_gen=n_gen,
        count_agrees=(n_real == n_gen),
        n_matched=len(pairs),
        n_unmatched_real=n_unmatched_real,
        n_unmatched_gen=n_unmatched_gen,
        primary=primary,
        pairs=pairs,
        mean_iou=fmean(ious) if ious else None,
        max_iou=max(ious) if ious else None,
        top_conf_real=max((d.score for d in real), default=None),
        top_conf_gen=max((d.score for d in gen), default=None),
        detected_but_unmatched=(
            geometry_comparable and status is DetectionStatus.BOTH and not pairs
        ),
        geometry_comparable=geometry_comparable,
        target_case=target_case,
        single_target=single,
    )


# --------------------------------------------------------------------------
# Sequence aggregation
# --------------------------------------------------------------------------

def _percentile(values: Sequence[float], q: float) -> float | None:
    """Linear-interpolated percentile (``q`` in [0, 1]); matches numpy's default."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    pos = (len(ordered) - 1) * max(0.0, min(1.0, q))
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    frac = pos - low
    return float(ordered[low] * (1.0 - frac) + ordered[high] * frac)


def _stats(values: Sequence[float], prefix: str) -> dict[str, Any]:
    if not values:
        return {
            f"{prefix}_n": 0,
            f"{prefix}_mean": None,
            f"{prefix}_median": None,
            f"{prefix}_min": None,
            f"{prefix}_max": None,
            f"{prefix}_p05": None,
            f"{prefix}_p95": None,
        }
    return {
        f"{prefix}_n": len(values),
        f"{prefix}_mean": float(fmean(values)),
        f"{prefix}_median": float(median(values)),
        f"{prefix}_min": float(min(values)),
        f"{prefix}_max": float(max(values)),
        f"{prefix}_p05": _percentile(values, 0.05),
        f"{prefix}_p95": _percentile(values, 0.95),
    }


def _rate(numerator: int, denominator: int) -> float | None:
    return (numerator / denominator) if denominator > 0 else None


@dataclass(frozen=True)
class SequenceSummary:
    """Aggregate agreement figures over a whole sequence (or a single frame pair).

    No ground truth exists, so nothing here is a miss rate or a false-positive
    rate. ``real_only_rate`` / ``gen_only_rate`` are *disagreement* rates
    between the two detector outputs.
    """

    n_samples: int
    n_evaluable: int
    n_excluded_neither: int
    n_excluded_out_of_range: int
    n_both: int
    n_real_only: int
    n_gen_only: int
    n_detected_but_unmatched: int
    n_matched_pairs: int

    detection_agreement_rate: float | None
    real_only_rate: float | None
    gen_only_rate: float | None
    count_agreement_rate: float | None
    match_rate_within_both: float | None

    #: Both / (Both + Real only): of the samples where the real stream found a
    #: person, the share where the generated stream found one too.
    detection_retention_rate: float | None = None
    #: Samples with a decodable counterpart on both sides (= n_samples - out_of_range).
    n_valid_samples: int = 0
    real_detection_rate: float | None = None
    gen_detection_rate: float | None = None
    #: n_evaluable / n_samples
    evaluable_rate: float | None = None

    #: False when the streams differ in resolution (no geometric figure exists).
    geometry_comparable: bool = True

    # Single Target Mode
    n_single_target: int = 0
    n_ambiguous: int = 0
    n_single_target_iou_zero: int = 0
    single_target_rate_within_both: float | None = None

    stats: dict[str, Any] = field(default_factory=dict)

    # Backwards-compatible aliases. The old names implied a ground truth that
    # does not exist; they are kept for API callers but no longer exported.
    @property
    def miss_rate(self) -> float | None:
        return self.real_only_rate

    @property
    def false_detection_rate(self) -> float | None:
        return self.gen_only_rate

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "n_samples": self.n_samples,
            "n_valid_samples": self.n_valid_samples,
            "n_evaluable": self.n_evaluable,
            "n_excluded_neither": self.n_excluded_neither,
            "n_excluded_out_of_range": self.n_excluded_out_of_range,
            "n_both": self.n_both,
            "n_real_only": self.n_real_only,
            "n_gen_only": self.n_gen_only,
            "n_detected_but_unmatched": self.n_detected_but_unmatched,
            "n_matched_pairs": self.n_matched_pairs,
            "geometry_comparable": self.geometry_comparable,
            "detection_retention_rate": self.detection_retention_rate,
            "real_detection_rate": self.real_detection_rate,
            "gen_detection_rate": self.gen_detection_rate,
            "evaluable_rate": self.evaluable_rate,
            "detection_agreement_rate": self.detection_agreement_rate,
            "real_only_rate": self.real_only_rate,
            "gen_only_rate": self.gen_only_rate,
            "count_agreement_rate": self.count_agreement_rate,
            "match_rate_within_both": self.match_rate_within_both,
            "n_single_target": self.n_single_target,
            "n_ambiguous": self.n_ambiguous,
            "n_single_target_iou_zero": self.n_single_target_iou_zero,
            "single_target_rate_within_both": self.single_target_rate_within_both,
        }
        out.update(self.stats)
        return out


def summarize(frames: Sequence[FrameEvaluation]) -> SequenceSummary:
    """Aggregate per-frame evaluations.

    Agreement rates use the **evaluable** frame count as denominator; frames
    where neither stream detected anything (and frames with no counterpart)
    are excluded from every such rate and every average. The per-stream
    detection rates use the **valid** sample count (everything except
    ``out_of_range``) because "neither" is a legitimate outcome for each
    stream on its own.
    """
    n_samples = len(frames)
    evaluable = [f for f in frames if f.evaluable]
    n_eval = len(evaluable)

    n_neither = sum(1 for f in frames if f.status is DetectionStatus.NEITHER)
    n_oor = sum(1 for f in frames if f.status is DetectionStatus.OUT_OF_RANGE)
    n_both = sum(1 for f in evaluable if f.status is DetectionStatus.BOTH)
    n_real_only = sum(1 for f in evaluable if f.status is DetectionStatus.REAL_ONLY)
    n_gen_only = sum(1 for f in evaluable if f.status is DetectionStatus.GEN_ONLY)
    n_unmatched_frames = sum(1 for f in evaluable if f.detected_but_unmatched)
    n_count_agree = sum(1 for f in evaluable if f.count_agrees)
    n_valid = n_samples - n_oor

    geometry_comparable = all(f.geometry_comparable for f in frames)

    all_pairs: list[PairMetrics] = [p for f in evaluable for p in f.pairs]
    primaries: list[PairMetrics] = [f.primary for f in evaluable if f.primary is not None]
    singles: list[SingleTargetMetrics] = [
        f.single_target for f in evaluable if f.single_target is not None
    ]
    n_ambiguous = sum(1 for f in evaluable if f.target_case is TargetCase.AMBIGUOUS)

    stats: dict[str, Any] = {}
    stats.update(_stats([p.iou for p in all_pairs], "iou"))
    stats.update(_stats([p.center_distance for p in all_pairs], "center_distance"))
    stats.update(
        _stats(
            [p.center_distance_norm for p in all_pairs if p.center_distance_norm is not None],
            "center_distance_norm",
        )
    )
    stats.update(_stats([p.conf_diff for p in all_pairs], "conf_diff"))
    stats.update(_stats([p.conf_abs_diff for p in all_pairs], "conf_abs_diff"))
    stats.update(_stats([p.conf_real for p in all_pairs], "conf_real_matched"))
    stats.update(_stats([p.conf_gen for p in all_pairs], "conf_gen_matched"))
    stats.update(_stats([p.iou for p in primaries], "primary_iou"))
    stats.update(
        _stats([p.center_distance for p in primaries], "primary_center_distance")
    )
    stats.update(_stats([p.conf_diff for p in primaries], "primary_conf_diff"))

    # Single Target Mode -- IoU 0 included on purpose.
    single_iou = [s.iou for s in singles if s.iou is not None]
    stats.update(_stats(single_iou, "single_iou"))
    stats.update(
        _stats([s.center_distance for s in singles if s.center_distance is not None],
               "single_center_distance")
    )
    stats.update(
        _stats([s.center_distance_norm for s in singles if s.center_distance_norm is not None],
               "single_center_distance_norm")
    )
    stats.update(_stats([s.conf_diff for s in singles], "single_conf_diff"))
    stats.update(_stats([s.conf_abs_diff for s in singles], "single_conf_abs_diff"))

    return SequenceSummary(
        n_samples=n_samples,
        n_evaluable=n_eval,
        n_excluded_neither=n_neither,
        n_excluded_out_of_range=n_oor,
        n_both=n_both,
        n_real_only=n_real_only,
        n_gen_only=n_gen_only,
        n_detected_but_unmatched=n_unmatched_frames,
        n_matched_pairs=len(all_pairs),
        detection_agreement_rate=_rate(n_both, n_eval),
        real_only_rate=_rate(n_real_only, n_eval),
        gen_only_rate=_rate(n_gen_only, n_eval),
        count_agreement_rate=_rate(n_count_agree, n_eval),
        match_rate_within_both=(
            _rate(n_both - n_unmatched_frames, n_both) if geometry_comparable else None
        ),
        detection_retention_rate=_rate(n_both, n_both + n_real_only),
        n_valid_samples=n_valid,
        real_detection_rate=_rate(n_both + n_real_only, n_valid),
        gen_detection_rate=_rate(n_both + n_gen_only, n_valid),
        evaluable_rate=_rate(n_eval, n_samples),
        geometry_comparable=geometry_comparable,
        n_single_target=len(singles),
        n_ambiguous=n_ambiguous,
        n_single_target_iou_zero=sum(1 for v in single_iou if v == 0.0),
        single_target_rate_within_both=_rate(len(singles), n_both),
        stats=stats,
    )


# --------------------------------------------------------------------------
# Tabular schema (shared by the CSV export and the UI table)
# --------------------------------------------------------------------------

FRAME_CSV_COLUMNS: tuple[str, ...] = (
    "sample_index",
    "timestamp_sec",
    "real_frame_index",
    "gen_frame_index",
    "status",
    "evaluable",
    "exclusion_reason",
    "n_real",
    "n_gen",
    "count_agrees",
    "n_matched",
    "n_unmatched_real",
    "n_unmatched_gen",
    "detected_but_unmatched",
    "top_conf_real",
    "top_conf_gen",
    "mean_iou",
    "max_iou",
    "primary_iou",
    "primary_center_dx",
    "primary_center_dy",
    "primary_center_distance",
    "primary_center_distance_norm",
    "primary_conf_real",
    "primary_conf_gen",
    "primary_conf_diff",
    "primary_conf_abs_diff",
    "primary_area_ratio",
    "primary_box_real",
    "primary_box_gen",
    # --- appended in the first review round (existing column order unchanged) ---
    "geometry_comparable",
    "target_case",
    "single_iou",
    "single_center_dx",
    "single_center_dy",
    "single_center_distance",
    "single_center_distance_norm",
    "single_conf_real",
    "single_conf_gen",
    "single_conf_diff",
    "single_conf_abs_diff",
)


def _fmt_box(box: tuple[float, float, float, float] | None) -> str | None:
    if box is None:
        return None
    return " ".join(f"{v:.2f}" for v in box)


def frame_to_row(frame: FrameEvaluation) -> dict[str, Any]:
    """Flatten one :class:`FrameEvaluation` into the CSV/table schema."""
    p = frame.primary
    st = frame.single_target
    row: dict[str, Any] = {
        "sample_index": frame.sample_index,
        "timestamp_sec": round(frame.timestamp_sec, 6),
        "real_frame_index": frame.real_frame_index,
        "gen_frame_index": frame.gen_frame_index,
        "status": frame.status.value,
        "evaluable": frame.evaluable,
        "exclusion_reason": frame.exclusion_reason,
        "n_real": frame.n_real,
        "n_gen": frame.n_gen,
        "count_agrees": frame.count_agrees,
        "n_matched": frame.n_matched,
        "n_unmatched_real": frame.n_unmatched_real,
        "n_unmatched_gen": frame.n_unmatched_gen,
        "detected_but_unmatched": frame.detected_but_unmatched,
        "top_conf_real": frame.top_conf_real,
        "top_conf_gen": frame.top_conf_gen,
        "mean_iou": frame.mean_iou,
        "max_iou": frame.max_iou,
        "primary_iou": p.iou if p else None,
        "primary_center_dx": p.center_dx if p else None,
        "primary_center_dy": p.center_dy if p else None,
        "primary_center_distance": p.center_distance if p else None,
        "primary_center_distance_norm": p.center_distance_norm if p else None,
        "primary_conf_real": p.conf_real if p else None,
        "primary_conf_gen": p.conf_gen if p else None,
        "primary_conf_diff": p.conf_diff if p else None,
        "primary_conf_abs_diff": p.conf_abs_diff if p else None,
        "primary_area_ratio": p.area_ratio if p else None,
        "primary_box_real": _fmt_box(p.box_real if p else None),
        "primary_box_gen": _fmt_box(p.box_gen if p else None),
        "geometry_comparable": frame.geometry_comparable,
        "target_case": frame.target_case.value,
        "single_iou": st.iou if st else None,
        "single_center_dx": st.center_dx if st else None,
        "single_center_dy": st.center_dy if st else None,
        "single_center_distance": st.center_distance if st else None,
        "single_center_distance_norm": st.center_distance_norm if st else None,
        "single_conf_real": st.conf_real if st else None,
        "single_conf_gen": st.conf_gen if st else None,
        "single_conf_diff": st.conf_diff if st else None,
        "single_conf_abs_diff": st.conf_abs_diff if st else None,
    }
    return {k: row[k] for k in FRAME_CSV_COLUMNS}


def frames_to_rows(frames: Sequence[FrameEvaluation]) -> list[dict[str, Any]]:
    return [frame_to_row(f) for f in frames]
