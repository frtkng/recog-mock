"""Geometry and matching. Pure logic -- no model, no video, no Gradio."""

import pytest

from app.metrics import (
    Detection,
    box_area,
    box_center,
    center_delta,
    center_distance,
    filter_detections,
    intersection_area,
    iou,
    match_detections,
    normalize_by_diagonal,
    pair_metrics,
)


def det(x1, y1, x2, y2, score=0.9, label="person"):
    return Detection(box=(x1, y1, x2, y2), score=score, label=label)


# --------------------------------------------------------------- box geometry

def test_box_area_and_center():
    assert box_area((0, 0, 10, 20)) == 200
    assert box_center((0, 0, 10, 20)) == (5.0, 10.0)


def test_box_area_of_degenerate_box_is_zero():
    assert box_area((10, 10, 10, 20)) == 0
    assert box_area((10, 10, 5, 5)) == 0  # inverted


def test_iou_identical_boxes_is_one():
    assert iou((0, 0, 10, 10), (0, 0, 10, 10)) == pytest.approx(1.0)


def test_iou_disjoint_boxes_is_zero():
    assert iou((0, 0, 10, 10), (20, 20, 30, 30)) == 0.0


def test_iou_touching_boxes_is_zero():
    # Sharing an edge is not overlap.
    assert iou((0, 0, 10, 10), (10, 0, 20, 10)) == 0.0


def test_iou_half_overlap():
    # Intersection 50, union 150 -> 1/3
    assert iou((0, 0, 10, 10), (5, 0, 15, 10)) == pytest.approx(1 / 3)


def test_iou_contained_box():
    # 25 / 100 = 0.25
    assert iou((0, 0, 10, 10), (0, 0, 5, 5)) == pytest.approx(0.25)


def test_iou_is_symmetric():
    a, b = (3, 4, 19, 27), (8, 1, 22, 20)
    assert iou(a, b) == pytest.approx(iou(b, a))


def test_iou_with_degenerate_box_is_zero():
    assert iou((0, 0, 10, 10), (5, 5, 5, 5)) == 0.0


def test_intersection_area():
    assert intersection_area((0, 0, 10, 10), (5, 5, 15, 15)) == 25


# ------------------------------------------------------------ centre distance

def test_center_delta_is_generated_minus_real():
    # Real centred at (5,5); generated centred at (8,9).
    dx, dy = center_delta((0, 0, 10, 10), (3, 4, 13, 14))
    assert (dx, dy) == pytest.approx((3.0, 4.0))


def test_center_delta_sign_flips_for_leftward_shift():
    dx, dy = center_delta((10, 10, 20, 20), (0, 10, 10, 20))
    assert dx == pytest.approx(-10.0)
    assert dy == pytest.approx(0.0)


def test_center_distance_is_euclidean():
    assert center_distance((0, 0, 10, 10), (3, 4, 13, 14)) == pytest.approx(5.0)


def test_normalize_by_diagonal():
    # 3-4-5 triangle: a 5px distance on a 3x4 frame is exactly 1 diagonal.
    assert normalize_by_diagonal(5.0, 3.0, 4.0) == pytest.approx(1.0)


def test_normalize_by_diagonal_rejects_degenerate_frame():
    assert normalize_by_diagonal(5.0, 0, 0) is None


# ---------------------------------------------------------------- pair metrics

def test_pair_metrics_confidence_difference_is_generated_minus_real():
    m = pair_metrics(det(0, 0, 10, 10, score=0.90), det(0, 0, 10, 10, score=0.70))
    assert m.conf_diff == pytest.approx(-0.20)
    assert m.conf_abs_diff == pytest.approx(0.20)
    assert m.conf_real == pytest.approx(0.90)
    assert m.conf_gen == pytest.approx(0.70)


def test_pair_metrics_area_ratio_and_normalised_distance():
    m = pair_metrics(
        det(0, 0, 10, 10), det(3, 4, 13, 14), frame_size=(300.0, 400.0)
    )
    assert m.iou == pytest.approx(iou((0, 0, 10, 10), (3, 4, 13, 14)))
    assert m.center_distance == pytest.approx(5.0)
    assert m.center_distance_norm == pytest.approx(5.0 / 500.0)
    assert m.area_ratio == pytest.approx(1.0)


def test_pair_metrics_area_ratio_is_none_for_degenerate_real_box():
    m = pair_metrics(det(5, 5, 5, 5), det(0, 0, 10, 10))
    assert m.area_ratio is None


def test_pair_metrics_without_frame_size_has_no_normalised_distance():
    assert pair_metrics(det(0, 0, 10, 10), det(1, 1, 11, 11)).center_distance_norm is None


# -------------------------------------------------------------------- matching

def test_match_detections_pairs_single_obvious_pair():
    result = match_detections([det(0, 0, 10, 10)], [det(1, 1, 11, 11)], iou_threshold=0.3)
    assert result.n_matched == 1
    assert result.matches[0].real_index == 0
    assert result.matches[0].gen_index == 0
    assert result.unmatched_real == ()
    assert result.unmatched_gen == ()


def test_match_detections_rejects_pair_below_threshold():
    # IoU here is 1/3; a 0.5 threshold must reject it.
    result = match_detections([det(0, 0, 10, 10)], [det(5, 0, 15, 10)], iou_threshold=0.5)
    assert result.n_matched == 0
    assert result.unmatched_real == (0,)
    assert result.unmatched_gen == (0,)


def test_match_detections_is_one_to_one():
    # Two generated boxes both overlap the single real box; only the better one wins.
    real = [det(0, 0, 10, 10)]
    gen = [det(5, 0, 15, 10), det(1, 1, 11, 11)]
    result = match_detections(real, gen, iou_threshold=0.1)
    assert result.n_matched == 1
    assert result.matches[0].gen_index == 1  # the higher-IoU candidate
    assert result.unmatched_gen == (0,)


def test_match_detections_prefers_higher_iou_globally():
    real = [det(0, 0, 10, 10), det(100, 100, 110, 110)]
    gen = [det(100, 100, 110, 110), det(0, 0, 10, 10)]
    result = match_detections(real, gen, iou_threshold=0.1)
    pairs = {(m.real_index, m.gen_index) for m in result.matches}
    assert pairs == {(0, 1), (1, 0)}


def test_match_detections_never_marries_non_overlapping_boxes_even_at_zero_threshold():
    # A threshold of 0 must not turn into nearest-centre matching.
    result = match_detections([det(0, 0, 10, 10)], [det(500, 500, 510, 510)], iou_threshold=0.0)
    assert result.n_matched == 0


def test_match_detections_handles_empty_inputs():
    assert match_detections([], [], 0.3).n_matched == 0
    assert match_detections([det(0, 0, 1, 1)], [], 0.3).unmatched_real == (0,)
    assert match_detections([], [det(0, 0, 1, 1)], 0.3).unmatched_gen == (0,)


def test_match_detections_is_deterministic_for_tied_candidates():
    real = [det(0, 0, 10, 10), det(0, 0, 10, 10)]
    gen = [det(0, 0, 10, 10), det(0, 0, 10, 10)]
    first = match_detections(real, gen, 0.3)
    for _ in range(5):
        assert match_detections(real, gen, 0.3) == first
    assert {(m.real_index, m.gen_index) for m in first.matches} == {(0, 0), (1, 1)}


def test_match_result_reports_all_unmatched_indices():
    real = [det(0, 0, 10, 10), det(50, 50, 60, 60)]
    gen = [det(1, 1, 11, 11), det(200, 200, 210, 210)]
    result = match_detections(real, gen, 0.3)
    assert result.n_matched == 1
    assert result.unmatched_real == (1,)
    assert result.unmatched_gen == (1,)


# ------------------------------------------------------------------ filtering

def test_filter_detections_threshold_is_inclusive():
    dets = [det(0, 0, 1, 1, score=0.5)]
    assert len(filter_detections(dets, score_threshold=0.5)) == 1
    assert len(filter_detections(dets, score_threshold=0.5000001)) == 0


def test_filter_detections_drops_other_classes():
    dets = [det(0, 0, 1, 1, score=0.9, label="car"), det(0, 0, 1, 1, score=0.9, label="person")]
    kept = filter_detections(dets, score_threshold=0.1, label="person")
    assert [d.label for d in kept] == ["person"]


def test_filter_detections_sorts_by_descending_score():
    dets = [det(0, 0, 1, 1, score=0.3), det(0, 0, 1, 1, score=0.95), det(0, 0, 1, 1, score=0.6)]
    kept = filter_detections(dets, score_threshold=0.0)
    assert [round(d.score, 2) for d in kept] == [0.95, 0.6, 0.3]
