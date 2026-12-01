"""Single Target Mode: 1:1 frames are scored without the IoU gate (review item #1)."""

import pytest

from app.evaluator import (
    FRAME_CSV_COLUMNS,
    DetectionStatus,
    TargetCase,
    evaluate_frame_pair,
    frame_to_row,
    summarize,
)
from app.metrics import Detection, single_target_metrics


def det(x1, y1, x2, y2, score=0.9):
    return Detection(box=(x1, y1, x2, y2), score=score)


def test_one_detection_each_is_a_single_target_frame():
    f = evaluate_frame_pair([det(0, 0, 10, 10, 0.9)], [det(1, 0, 11, 10, 0.7)])
    assert f.target_case is TargetCase.SINGLE
    assert f.single_target is not None
    assert f.single_target.iou == pytest.approx(90 / 110)
    assert f.single_target.center_dx == pytest.approx(1.0)
    assert f.single_target.conf_diff == pytest.approx(-0.2)


def test_single_target_is_computed_below_the_iou_match_threshold():
    # IoU = 1/3 is below a 0.5 match threshold: no IoU-matched pair, but the
    # single-target figures still exist.
    f = evaluate_frame_pair([det(0, 0, 10, 10)], [det(5, 0, 15, 10)], iou_threshold=0.5)
    assert f.primary is None
    assert f.detected_but_unmatched is True
    assert f.single_target.iou == pytest.approx(1 / 3)


def test_zero_iou_is_a_real_single_target_data_point():
    f = evaluate_frame_pair([det(0, 0, 10, 10, 0.8)], [det(100, 100, 110, 110, 0.6)])
    assert f.primary is None
    assert f.single_target.iou == 0.0
    assert f.single_target.center_distance == pytest.approx((100**2 + 100**2) ** 0.5)
    s = summarize([f])
    assert s.n_single_target == 1
    assert s.n_single_target_iou_zero == 1
    assert s.stats["single_iou_n"] == 1
    assert s.stats["single_iou_mean"] == 0.0
    # The IoU-matching figures stay empty, as before.
    assert s.stats["iou_n"] == 0


def test_zero_iou_pulls_the_single_target_mean_down():
    frames = [
        evaluate_frame_pair([det(0, 0, 10, 10)], [det(0, 0, 10, 10)]),        # IoU 1
        evaluate_frame_pair([det(0, 0, 10, 10)], [det(50, 50, 60, 60)]),      # IoU 0
    ]
    s = summarize(frames)
    assert s.stats["single_iou_mean"] == pytest.approx(0.5)
    assert s.stats["iou_mean"] == pytest.approx(1.0)  # matching ignores the 0


@pytest.mark.parametrize(
    "n_real, n_gen",
    [(2, 1), (1, 2), (2, 2), (3, 1)],
)
def test_multiple_detections_are_ambiguous_not_single(n_real, n_gen):
    real = [det(i * 20, 0, i * 20 + 10, 10) for i in range(n_real)]
    gen = [det(i * 20, 0, i * 20 + 10, 10) for i in range(n_gen)]
    f = evaluate_frame_pair(real, gen)
    assert f.status is DetectionStatus.BOTH
    assert f.target_case is TargetCase.AMBIGUOUS
    assert f.single_target is None


@pytest.mark.parametrize(
    "real, gen",
    [([det(0, 0, 10, 10)], []), ([], [det(0, 0, 10, 10)]), ([], [])],
)
def test_non_both_frames_are_not_applicable(real, gen):
    f = evaluate_frame_pair(real, gen)
    assert f.target_case is TargetCase.NOT_APPLICABLE
    assert f.single_target is None


def test_summary_splits_both_into_single_and_ambiguous():
    frames = [
        evaluate_frame_pair([det(0, 0, 10, 10)], [det(0, 0, 10, 10)]),
        evaluate_frame_pair([det(0, 0, 10, 10), det(20, 0, 30, 10)], [det(0, 0, 10, 10)]),
        evaluate_frame_pair([det(0, 0, 10, 10)], []),
    ]
    s = summarize(frames)
    assert s.n_both == 2
    assert s.n_single_target == 1
    assert s.n_ambiguous == 1
    assert s.single_target_rate_within_both == pytest.approx(0.5)


def test_single_target_columns_are_exported():
    row = frame_to_row(evaluate_frame_pair([det(0, 0, 10, 10, 0.9)], [det(100, 0, 110, 10, 0.5)]))
    assert tuple(row) == FRAME_CSV_COLUMNS
    assert row["target_case"] == "single"
    assert row["single_iou"] == 0.0
    assert row["single_conf_diff"] == pytest.approx(-0.4)
    assert row["primary_iou"] is None


def test_existing_columns_keep_their_order():
    # New columns are appended; the original 30 keep their positions.
    assert FRAME_CSV_COLUMNS[0] == "sample_index"
    assert FRAME_CSV_COLUMNS[29] == "primary_box_gen"
    assert FRAME_CSV_COLUMNS[30:32] == ("geometry_comparable", "target_case")


def test_single_target_metrics_without_geometry_keep_confidence():
    m = single_target_metrics(det(0, 0, 10, 10, 0.9), det(0, 0, 10, 10, 0.6), geometry_comparable=False)
    assert m.iou is None and m.center_distance is None and m.center_dx is None
    assert m.conf_diff == pytest.approx(-0.3)
    assert m.geometry_comparable is False
