"""Different resolutions => no geometric comparison at all (review item #2)."""

import numpy as np
import pytest

from app.alignment import StreamTiming, build_alignment
from app.config import EvalConfig, InferenceConfig
from app.evaluator import DetectionStatus, TargetCase, evaluate_frame_pair, summarize
from app.media import MediaInfo
from app.metrics import Detection
from app.pipeline import (
    ComparisonRun,
    StreamRun,
    _status_caption,
    evaluate_comparison,
    render_comparison_frame,
)
from app.report import summary_markdown


def det(x1, y1, x2, y2, score=0.9):
    return Detection(box=(x1, y1, x2, y2), score=score)


def media(name, width, height, frames=3, fps=10.0):
    return MediaInfo(
        path=f"/nonexistent/{name}", name=name, kind="video", width=width, height=height,
        fps=fps, frame_count=frames, duration_sec=frames / fps, fourcc="avc1",
        size_bytes=1, sha256="0" * 64,
    )


def run_with(real_media, gen_media, real_dets, gen_dets):
    plan = build_alignment(real_media.timing("real"), gen_media.timing("generated"))
    return ComparisonRun(
        real=StreamRun("real", real_media, dict(enumerate(real_dets))),
        gen=StreamRun("generated", gen_media, dict(enumerate(gen_dets))),
        plan=plan, inference_cfg=InferenceConfig(), eval_cfg=EvalConfig(), resolved={},
    )


def test_frame_without_geometry_has_no_iou_or_matching():
    f = evaluate_frame_pair([det(0, 0, 10, 10)], [det(0, 0, 10, 10)], geometry_comparable=False)
    assert f.status is DetectionStatus.BOTH
    assert f.geometry_comparable is False
    assert f.primary is None and f.pairs == () and f.n_matched == 0
    assert f.mean_iou is None
    # "No match" would be a geometric verdict; it must not be claimed either.
    assert f.detected_but_unmatched is False
    assert f.target_case is TargetCase.SINGLE
    assert f.single_target.iou is None
    assert f.single_target.conf_diff == pytest.approx(0.0)


def test_pipeline_refuses_geometry_when_resolutions_differ():
    # Identical normalised boxes: a naive rescale would report IoU = 1.0.
    run = run_with(
        media("real.mp4", 1920, 1080), media("gen.mp4", 960, 540),
        [[det(0, 0, 192, 108, 0.9)]] * 3, [[det(0, 0, 96, 54, 0.7)]] * 3,
    )
    result = evaluate_comparison(run, EvalConfig())
    s = result.summary
    assert s.geometry_comparable is False
    assert s.n_both == 3
    assert s.stats["iou_n"] == 0
    assert s.stats["single_iou_n"] == 0
    assert s.stats["center_distance_n"] == 0
    assert s.stats["center_distance_norm_n"] == 0
    assert s.match_rate_within_both is None
    # Presence and confidence remain valid.
    assert s.detection_retention_rate == pytest.approx(1.0)
    assert s.stats["single_conf_diff_mean"] == pytest.approx(-0.2)
    assert all(f.primary is None for f in result.frames)


def test_same_resolution_keeps_geometry():
    run = run_with(
        media("real.mp4", 640, 480), media("gen.mp4", 640, 480),
        [[det(0, 0, 10, 10)]] * 3, [[det(0, 0, 10, 10)]] * 3,
    )
    s = evaluate_comparison(run, EvalConfig()).summary
    assert s.geometry_comparable is True
    assert s.stats["single_iou_mean"] == pytest.approx(1.0)
    assert s.match_rate_within_both == pytest.approx(1.0)


def test_same_aspect_ratio_is_still_refused():
    # 16:9 at two sizes: still a different raster, still no geometry.
    run = run_with(
        media("real.mp4", 1280, 720), media("gen.mp4", 1920, 1080),
        [[det(0, 0, 10, 10)]] * 3, [[det(0, 0, 15, 15)]] * 3,
    )
    assert evaluate_comparison(run, EvalConfig()).summary.geometry_comparable is False


def test_alignment_finding_says_geometry_is_disabled():
    plan = build_alignment(
        StreamTiming("real", 30.0, 30, 1.0, 1920, 1080),
        StreamTiming("generated", 30.0, 30, 1.0, 960, 540),
    )
    message = next(f.message for f in plan.findings if "resolutions differ" in f.message)
    assert "disabled" in message
    assert "read center_distance_norm instead" not in message
    assert plan.as_dict()["geometry_comparable"] is False


def test_summary_markdown_flags_disabled_geometry():
    frames = [evaluate_frame_pair([det(0, 0, 10, 10)], [det(0, 0, 10, 10)], geometry_comparable=False)]
    text = summary_markdown(summarize(frames))
    assert "Geometric metrics are disabled" in text


def test_caption_does_not_report_geometry_across_resolutions():
    f = evaluate_frame_pair([det(0, 0, 10, 10)], [det(0, 0, 10, 10)], geometry_comparable=False)
    assert "geometry n/a" in _status_caption(f, single_target_mode=True)
    assert "geometry n/a" in _status_caption(f, single_target_mode=False)
    assert "IoU" not in _status_caption(f, single_target_mode=False)


def test_render_does_not_overlay_counterpart_across_resolutions():
    real = np.zeros((40, 60, 3), np.uint8)
    gen = np.zeros((20, 30, 3), np.uint8)
    f = evaluate_frame_pair([det(0, 0, 5, 5)], [det(10, 10, 20, 18)], geometry_comparable=False)
    # Without a counterpart overlay, the real panel only carries its own box.
    with_overlay_disabled = render_comparison_frame(
        real, gen, [det(0, 0, 5, 5)], [det(10, 10, 20, 18)], f, fallback_size=(60, 40),
    )
    explicit_off = render_comparison_frame(
        real, gen, [det(0, 0, 5, 5)], [det(10, 10, 20, 18)], f, fallback_size=(60, 40),
        overlay_counterpart=False,
    )
    assert np.array_equal(with_overlay_disabled, explicit_off)
