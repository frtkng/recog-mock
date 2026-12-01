"""Frame status classification and sequence aggregation."""

import pytest

from app.evaluator import (
    FRAME_CSV_COLUMNS,
    DetectionStatus,
    _percentile,
    evaluate_frame_pair,
    frame_to_row,
    summarize,
)
from app.metrics import Detection


def det(x1, y1, x2, y2, score=0.9):
    return Detection(box=(x1, y1, x2, y2), score=score)


A = det(0, 0, 10, 10, score=0.90)
A_SHIFTED = det(1, 1, 11, 11, score=0.80)
FAR = det(500, 500, 510, 510, score=0.85)


# ----------------------------------------------------------- frame statuses

def test_both_detected_and_matched():
    frame = evaluate_frame_pair([A], [A_SHIFTED], iou_threshold=0.3)
    assert frame.status is DetectionStatus.BOTH
    assert frame.evaluable is True
    assert frame.n_matched == 1
    assert frame.primary is not None
    assert frame.localization_comparable is True
    assert frame.detected_but_unmatched is False


def test_real_only_is_a_generated_miss():
    frame = evaluate_frame_pair([A], [])
    assert frame.status is DetectionStatus.REAL_ONLY
    assert frame.evaluable is True
    assert frame.primary is None
    assert frame.top_conf_real == pytest.approx(0.90)
    assert frame.top_conf_gen is None


def test_gen_only_is_a_generated_false_positive():
    frame = evaluate_frame_pair([], [A])
    assert frame.status is DetectionStatus.GEN_ONLY
    assert frame.evaluable is True
    assert frame.primary is None


def test_neither_detected_is_excluded_from_evaluation():
    frame = evaluate_frame_pair([], [])
    assert frame.status is DetectionStatus.NEITHER
    assert frame.evaluable is False
    assert frame.exclusion_reason is not None
    assert "excluded" in frame.exclusion_reason
    # It is still reported, not dropped.
    assert frame.n_real == 0 and frame.n_gen == 0


def test_out_of_range_is_excluded_and_distinct_from_neither():
    frame = evaluate_frame_pair([A], [A], out_of_range=True)
    assert frame.status is DetectionStatus.OUT_OF_RANGE
    assert frame.evaluable is False
    assert frame.status is not DetectionStatus.NEITHER


def test_both_detected_but_no_box_match_is_flagged_separately():
    frame = evaluate_frame_pair([A], [FAR], iou_threshold=0.3)
    assert frame.status is DetectionStatus.BOTH       # both saw a person
    assert frame.evaluable is True
    assert frame.n_matched == 0                       # but not the same one
    assert frame.primary is None
    assert frame.detected_but_unmatched is True
    assert frame.localization_comparable is False


def test_count_agreement_tracks_instance_counts():
    assert evaluate_frame_pair([A], [A_SHIFTED]).count_agrees is True
    assert evaluate_frame_pair([A, FAR], [A_SHIFTED]).count_agrees is False


def test_primary_pair_follows_the_highest_confidence_real_detection():
    real = [det(0, 0, 10, 10, score=0.40), det(100, 100, 110, 110, score=0.95)]
    gen = [det(1, 1, 11, 11, score=0.50), det(101, 101, 111, 111, score=0.60)]
    frame = evaluate_frame_pair(real, gen, iou_threshold=0.3)
    assert frame.n_matched == 2
    assert frame.primary is not None
    assert frame.primary.conf_real == pytest.approx(0.95)
    assert frame.primary.conf_gen == pytest.approx(0.60)


def test_frame_carries_timestamps_and_source_indices():
    frame = evaluate_frame_pair(
        [A], [A_SHIFTED], sample_index=7, timestamp_sec=1.25,
        real_frame_index=30, gen_frame_index=31,
    )
    assert frame.sample_index == 7
    assert frame.timestamp_sec == pytest.approx(1.25)
    assert frame.real_frame_index == 30
    assert frame.gen_frame_index == 31


def test_mean_and_max_iou_over_multiple_pairs():
    real = [det(0, 0, 10, 10), det(100, 100, 110, 110)]
    gen = [det(0, 0, 10, 10), det(105, 100, 115, 110)]
    frame = evaluate_frame_pair(real, gen, iou_threshold=0.1)
    assert frame.max_iou == pytest.approx(1.0)
    assert frame.mean_iou == pytest.approx((1.0 + 1 / 3) / 2)


# ------------------------------------------------------------- aggregation

def test_percentile_uses_linear_interpolation():
    values = [1, 2, 3, 4]
    assert _percentile(values, 0.5) == pytest.approx(2.5)
    assert _percentile(values, 0.0) == pytest.approx(1.0)
    assert _percentile(values, 1.0) == pytest.approx(4.0)
    assert _percentile(values, 0.05) == pytest.approx(1.15)
    assert _percentile([], 0.5) is None
    assert _percentile([42], 0.9) == pytest.approx(42.0)


def test_summary_excludes_both_undetected_frames_from_every_rate():
    """The headline guarantee: empty frames cannot inflate agreement."""
    frames = [
        evaluate_frame_pair([A], [A_SHIFTED], sample_index=0),  # both
        evaluate_frame_pair([A], [], sample_index=1),           # generated missed
        *[evaluate_frame_pair([], [], sample_index=i) for i in range(2, 100)],  # 98 empty
    ]
    summary = summarize(frames)

    assert summary.n_samples == 100
    assert summary.n_excluded_neither == 98
    assert summary.n_evaluable == 2
    # 1 of 2 evaluable frames agreed -> 50%, NOT 99/100.
    assert summary.detection_agreement_rate == pytest.approx(0.5)
    assert summary.miss_rate == pytest.approx(0.5)
    assert summary.false_detection_rate == pytest.approx(0.0)


def test_summary_rates_are_none_when_nothing_is_evaluable():
    summary = summarize([evaluate_frame_pair([], []) for _ in range(5)])
    assert summary.n_evaluable == 0
    assert summary.detection_agreement_rate is None
    assert summary.miss_rate is None
    assert summary.stats["iou_mean"] is None


def test_summary_counts_each_status():
    frames = [
        evaluate_frame_pair([A], [A_SHIFTED]),
        evaluate_frame_pair([A], []),
        evaluate_frame_pair([], [A]),
        evaluate_frame_pair([], []),
        evaluate_frame_pair([A], [A], out_of_range=True),
    ]
    summary = summarize(frames)
    assert (summary.n_both, summary.n_real_only, summary.n_gen_only) == (1, 1, 1)
    assert summary.n_excluded_neither == 1
    assert summary.n_excluded_out_of_range == 1
    assert summary.n_evaluable == 3


def test_summary_statistics_only_use_matched_pairs():
    frames = [
        evaluate_frame_pair([A], [A]),                      # IoU 1.0, conf diff 0
        evaluate_frame_pair([A], [det(5, 0, 15, 10, 0.5)]),  # IoU 1/3, conf diff -0.4
        evaluate_frame_pair([A], []),                        # no pair -> ignored by stats
        evaluate_frame_pair([], []),                         # excluded entirely
    ]
    summary = summarize(frames)
    assert summary.n_matched_pairs == 2
    assert summary.stats["iou_n"] == 2
    assert summary.stats["iou_mean"] == pytest.approx((1.0 + 1 / 3) / 2)
    assert summary.stats["conf_diff_mean"] == pytest.approx((0.0 - 0.4) / 2)
    assert summary.stats["conf_abs_diff_mean"] == pytest.approx(0.4 / 2)


def test_match_rate_within_both_isolates_localisation_disagreement():
    frames = [
        evaluate_frame_pair([A], [A_SHIFTED]),  # both + matched
        evaluate_frame_pair([A], [FAR]),        # both + unmatched
    ]
    summary = summarize(frames)
    assert summary.n_both == 2
    assert summary.n_detected_but_unmatched == 1
    assert summary.match_rate_within_both == pytest.approx(0.5)
    # Detection agreement is still 100%: both streams saw a person each time.
    assert summary.detection_agreement_rate == pytest.approx(1.0)


def test_summarize_of_empty_sequence_is_safe():
    summary = summarize([])
    assert summary.n_samples == 0
    assert summary.detection_agreement_rate is None


# ------------------------------------------------------------- CSV schema

def test_frame_row_matches_the_declared_schema_exactly():
    row = frame_to_row(evaluate_frame_pair([A], [A_SHIFTED], frame_size=(640.0, 480.0)))
    assert tuple(row.keys()) == FRAME_CSV_COLUMNS


def test_frame_row_leaves_metric_cells_empty_when_nothing_matched():
    row = frame_to_row(evaluate_frame_pair([], []))
    assert row["status"] == "neither"
    assert row["evaluable"] is False
    assert row["primary_iou"] is None
    assert row["primary_conf_diff"] is None


def test_frame_row_serialises_boxes_as_text():
    row = frame_to_row(evaluate_frame_pair([A], [A_SHIFTED]))
    assert row["primary_box_real"] == "0.00 0.00 10.00 10.00"
    assert row["primary_box_gen"] == "1.00 1.00 11.00 11.00"
