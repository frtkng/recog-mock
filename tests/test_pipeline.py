"""Cache -> threshold -> evaluation wiring, exercised without loading the model.

A :class:`~app.pipeline.ComparisonRun` is just cached raw detections plus a
sampling plan, so the whole evaluation path can be driven from hand-built data.
"""

import pytest

from app.alignment import build_alignment
from app.config import EvalConfig, InferenceConfig
from app.evaluator import DetectionStatus
from app.media import MediaInfo
from app.metrics import Detection
from app.pipeline import ComparisonRun, StreamRun, evaluate_comparison


def det(x1, y1, x2, y2, score=0.9):
    return Detection(box=(x1, y1, x2, y2), score=score)


def media(name="clip.mp4", fps=10.0, frames=10, width=640, height=480):
    return MediaInfo(
        path=f"/nonexistent/{name}", name=name, kind="video",
        width=width, height=height, fps=fps, frame_count=frames,
        duration_sec=frames / fps, fourcc="avc1", size_bytes=1, sha256="0" * 64,
    )


def make_run(real_dets, gen_dets, *, real_media=None, gen_media=None, eval_cfg=None):
    """Build a run whose cache holds one entry per frame index."""
    real_media = real_media or media("real.mp4", frames=len(real_dets))
    gen_media = gen_media or media("gen.mp4", frames=len(gen_dets))
    plan = build_alignment(real_media.timing("real"), gen_media.timing("generated"))
    real = StreamRun("real", real_media, {i: d for i, d in enumerate(real_dets)})
    gen = StreamRun("generated", gen_media, {i: d for i, d in enumerate(gen_dets)})
    return ComparisonRun(
        real=real, gen=gen, plan=plan,
        inference_cfg=InferenceConfig(),
        eval_cfg=eval_cfg or EvalConfig(),
        resolved={},
    )


# ------------------------------------------------------------- basic wiring

def test_evaluation_scores_every_sample_in_the_plan():
    run = make_run(
        [[det(0, 0, 10, 10, 0.9)]] * 5,
        [[det(1, 1, 11, 11, 0.8)]] * 5,
    )
    result = evaluate_comparison(run, EvalConfig(score_threshold=0.5))
    assert len(result.frames) == run.plan.n_samples == 5
    assert all(f.status is DetectionStatus.BOTH for f in result.frames)
    assert result.summary.detection_agreement_rate == pytest.approx(1.0)


def test_normalised_distance_uses_the_real_stream_frame_size():
    # A 3-4-5 shift of a large box: centres 5 px apart, IoU still well above the
    # default match threshold, on a 300x400 frame whose diagonal is exactly 500.
    # Both streams share the resolution: geometry across different resolutions
    # is refused by design (see test_geometry_is_refused_when_resolutions_differ).
    run = make_run(
        [[det(0, 0, 100, 100)]], [[det(3, 4, 103, 104)]],
        real_media=media("real.mp4", frames=1, width=300, height=400),
        gen_media=media("gen.mp4", frames=1, width=300, height=400),
    )
    result = evaluate_comparison(run, EvalConfig())
    primary = result.frames[0].primary
    assert primary.center_distance == pytest.approx(5.0)
    assert primary.center_distance_norm == pytest.approx(5.0 / 500.0)


# ----------------------------------------------- re-thresholding from cache

def test_raising_the_threshold_drops_low_confidence_detections_without_reinference():
    """The slider is a filter over the cache -- the same run yields both answers."""
    run = make_run([[det(0, 0, 10, 10, 0.90)]] * 3, [[det(1, 1, 11, 11, 0.40)]] * 3)

    low = evaluate_comparison(run, EvalConfig(score_threshold=0.30))
    assert [f.status for f in low.frames] == [DetectionStatus.BOTH] * 3
    assert low.summary.detection_agreement_rate == pytest.approx(1.0)

    high = evaluate_comparison(run, EvalConfig(score_threshold=0.50))
    # The generated detections fall away; the real ones survive.
    assert [f.status for f in high.frames] == [DetectionStatus.REAL_ONLY] * 3
    assert high.summary.detection_agreement_rate == pytest.approx(0.0)
    assert high.summary.miss_rate == pytest.approx(1.0)


def test_threshold_can_make_a_frame_unevaluable_on_both_sides():
    run = make_run([[det(0, 0, 10, 10, 0.2)]], [[det(1, 1, 11, 11, 0.2)]])
    result = evaluate_comparison(run, EvalConfig(score_threshold=0.5))
    assert result.frames[0].status is DetectionStatus.NEITHER
    assert result.summary.n_evaluable == 0
    assert result.summary.detection_agreement_rate is None


def test_iou_threshold_changes_matching_not_detection_status():
    run = make_run([[det(0, 0, 10, 10)]], [[det(5, 0, 15, 10)]])  # IoU = 1/3

    lenient = evaluate_comparison(run, EvalConfig(iou_match_threshold=0.3))
    assert lenient.frames[0].n_matched == 1
    assert lenient.summary.match_rate_within_both == pytest.approx(1.0)

    strict = evaluate_comparison(run, EvalConfig(iou_match_threshold=0.5))
    assert strict.frames[0].n_matched == 0
    assert strict.frames[0].status is DetectionStatus.BOTH  # both still saw a person
    assert strict.frames[0].detected_but_unmatched is True
    assert strict.summary.match_rate_within_both == pytest.approx(0.0)


# --------------------------------------------------------------- edge cases

def test_undecodable_frame_is_excluded_rather_than_counted_as_empty():
    """A cache entry of None means "no frame", which is not "no person"."""
    run = make_run(
        [[det(0, 0, 10, 10)], None, [det(0, 0, 10, 10)]],
        [[det(1, 1, 11, 11)], [det(1, 1, 11, 11)], [det(1, 1, 11, 11)]],
    )
    result = evaluate_comparison(run, EvalConfig())
    assert result.frames[1].status is DetectionStatus.OUT_OF_RANGE
    assert result.frames[1].evaluable is False
    assert result.summary.n_excluded_out_of_range == 1
    assert result.summary.n_excluded_neither == 0
    assert result.summary.n_evaluable == 2


def test_filtered_detections_are_returned_for_rendering():
    run = make_run([[det(0, 0, 10, 10, 0.9), det(50, 50, 60, 60, 0.2)]], [[det(1, 1, 11, 11, 0.8)]])
    result = evaluate_comparison(run, EvalConfig(score_threshold=0.5))
    assert len(result.real_filtered[0]) == 1   # the 0.2 box is filtered out
    assert len(result.gen_filtered[0]) == 1
    assert result.real_filtered[0][0].score == pytest.approx(0.9)


def test_shorter_generated_stream_truncates_the_evaluation_window():
    run = make_run(
        [[det(0, 0, 10, 10)]] * 10,
        [[det(1, 1, 11, 11)]] * 4,
        real_media=media("real.mp4", fps=10.0, frames=10),
        gen_media=media("gen.mp4", fps=10.0, frames=4),
    )
    result = evaluate_comparison(run, EvalConfig())
    assert len(result.frames) == 4                      # window stops with the shorter stream
    assert run.plan.has_warnings is True
    assert result.summary.n_evaluable == 4


def test_a_mostly_empty_sequence_does_not_inflate_agreement():
    """End-to-end form of the exclusion rule, through the pipeline."""
    real = [[det(0, 0, 10, 10, 0.9)], [det(0, 0, 10, 10, 0.9)]] + [[]] * 48
    gen = [[det(1, 1, 11, 11, 0.9)], []] + [[]] * 48
    run = make_run(real, gen)
    summary = evaluate_comparison(run, EvalConfig()).summary
    assert summary.n_samples == 50
    assert summary.n_excluded_neither == 48
    assert summary.n_evaluable == 2
    assert summary.detection_agreement_rate == pytest.approx(0.5)


def test_stream_run_reports_which_frames_still_need_inference():
    stream = StreamRun("real", media(), {0: [], 2: []})
    assert stream.missing([0, 1, 2, 3]) == [1, 3]
    assert stream.missing([0, 2]) == []


def test_each_inference_pass_logs_device_frames_and_timing(caplog, monkeypatch):
    """Evidence line for GPU runs: device, frame count, model vs total time."""
    import numpy as np

    from app import pipeline
    from app.config import InferenceConfig

    class FakeDetector:
        cfg = InferenceConfig(batch_size=2)
        device = "cuda:0"

        def detect_batch(self, frames):
            return [[det(0, 0, 10, 10)] for _ in frames]

    frames = [np.zeros((4, 4, 3), np.uint8)] * 3
    monkeypatch.setattr(pipeline, "iter_frames_at", lambda path, idx: iter(frames[: len(idx)]))
    stream = StreamRun("real", media("real.mp4", frames=3))
    with caplog.at_level("INFO", logger="app.pipeline"):
        assert pipeline.ensure_detections(stream, FakeDetector(), [0, 1, 2]) == 3
        assert pipeline.ensure_detections(stream, FakeDetector(), [0, 1, 2]) == 0  # cached: no line
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("inference")]
    assert len(lines) == 1
    assert "3 frame(s) on cuda:0" in lines[0] and "ms/frame" in lines[0]


def test_single_input_table_shows_category_and_confidence():
    """The UI table lists the category next to each confidence (browser E2E checks it)."""
    from types import SimpleNamespace

    import pandas as pd

    from app.ui import _detections_dataframe

    result = SimpleNamespace(detections=[[det(0, 0, 10, 10, 0.9)], []], timestamps=[0.0, 0.1], frame_indices=[0, 1])
    df = _detections_dataframe(result)
    assert list(df.columns[:5]) == ["sample", "t_sec", "frame", "detection", "label"]
    assert df.loc[0, "label"] == "person" and df.loc[0, "confidence"] == 0.9
    assert pd.isna(df.loc[1, "label"])   # sample without detections is still listed
