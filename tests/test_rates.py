"""Detection Retention Rate and per-stream rates; no ground-truth wording (review item #3/#4)."""

import pytest

from app.alignment import TIMING_PRECONDITIONS, StreamTiming, build_alignment
from app.evaluator import DetectionStatus, evaluate_frame_pair, summarize
from app.metrics import Detection
from app.plots import STATUS_DISPLAY
from app.report import alignment_markdown, summary_markdown, write_summary_csv


def det(x1=0, y1=0, x2=10, y2=10, score=0.9):
    return Detection(box=(x1, y1, x2, y2), score=score)


def frames_from(spec):
    """spec: string of B (both), R (real only), G (gen only), N (neither), O (out of range)."""
    out = []
    for i, c in enumerate(spec):
        real = [det()] if c in "BR" else []
        gen = [det()] if c in "BG" else []
        out.append(evaluate_frame_pair(real, gen, sample_index=i, out_of_range=(c == "O")))
    return out


def test_detection_retention_rate_is_both_over_both_plus_real_only():
    s = summarize(frames_from("BBBRGN"))
    assert s.detection_retention_rate == pytest.approx(3 / 4)


def test_retention_ignores_generated_only_and_neither():
    a = summarize(frames_from("BBR"))
    b = summarize(frames_from("BBRGGGNNN"))
    assert a.detection_retention_rate == b.detection_retention_rate == pytest.approx(2 / 3)


def test_retention_is_undefined_without_real_detections():
    assert summarize(frames_from("GGNN")).detection_retention_rate is None


def test_per_stream_detection_rates_use_valid_samples():
    # 6 samples, 1 out of range -> 5 valid. Real detects in B,B,R = 3; gen in B,B,G = 3.
    s = summarize(frames_from("BBRGNO"))
    assert s.n_valid_samples == 5
    assert s.real_detection_rate == pytest.approx(3 / 5)
    assert s.gen_detection_rate == pytest.approx(3 / 5)


def test_evaluable_rate_is_evaluable_over_all_samples():
    s = summarize(frames_from("BRNNO"))
    assert s.n_evaluable == 2
    assert s.evaluable_rate == pytest.approx(2 / 5)


def test_rates_are_none_on_an_empty_sequence():
    s = summarize([])
    assert s.detection_retention_rate is None
    assert s.real_detection_rate is None
    assert s.evaluable_rate is None


def test_old_names_remain_as_aliases_but_are_not_exported():
    s = summarize(frames_from("BRG"))
    assert s.miss_rate == s.real_only_rate == pytest.approx(1 / 3)
    assert s.false_detection_rate == s.gen_only_rate == pytest.approx(1 / 3)
    exported = s.as_dict()
    assert "miss_rate" not in exported
    assert "false_detection_rate" not in exported
    for key in ("detection_retention_rate", "real_detection_rate", "gen_detection_rate", "evaluable_rate"):
        assert key in exported


def test_summary_csv_carries_the_new_rates(tmp_path):
    path = write_summary_csv(summarize(frames_from("BBR")), tmp_path / "summary.csv")
    text = path.read_text()
    assert "detection_retention_rate,0.666667" in text
    assert "miss_rate" not in text


def test_summary_markdown_avoids_ground_truth_language():
    text = summary_markdown(summarize(frames_from("BBRG")))
    assert "Detection retention rate" in text
    assert "Real-stream detection rate" in text
    assert "Generated-stream detection rate" in text
    assert "Evaluable rate" in text
    assert "No ground truth" in text
    for banned in ("Missed in generated", "False in generated", "false positive", "miss rate"):
        assert banned.lower() not in text.lower().replace("not** miss or false-positive", "")


def test_status_labels_avoid_ground_truth_language():
    for status in (DetectionStatus.REAL_ONLY, DetectionStatus.GEN_ONLY):
        label = STATUS_DISPLAY[status][0].lower()
        assert "missed" not in label and "false positive" not in label


# ------------------------------------------------ timing preconditions (#4)

def test_preconditions_name_cfr_and_synchronisation():
    joined = " ".join(TIMING_PRECONDITIONS).lower()
    assert "constant frame rate" in joined
    assert "synchronised" in joined


def test_preconditions_are_recorded_and_shown():
    plan = build_alignment(
        StreamTiming("real", 30.0, 30, 1.0, 640, 480),
        StreamTiming("generated", 30.0, 30, 1.0, 640, 480),
    )
    assert plan.as_dict()["preconditions"] == list(TIMING_PRECONDITIONS)
    text = alignment_markdown(plan)
    assert "Preconditions (assumed, not verified)" in text
    assert "constant frame rate" in text.lower()
