"""Time-correspondence checking and the common evaluation timebase."""

import pytest

from app.alignment import StreamTiming, build_alignment, nearest_frame_index


def timing(label="real", fps=30.0, frames=300, width=1920, height=1080):
    return StreamTiming(
        label=label, fps=fps, frame_count=frames,
        duration_sec=(frames / fps if fps else 0.0),
        width=width, height=height,
    )


def messages(plan, level=None):
    return [f.message for f in plan.findings if level is None or f.level == level]


# ------------------------------------------------------- nearest frame index

def test_nearest_frame_index_rounds_to_the_closest_frame():
    assert nearest_frame_index(1.0, 30.0, 300) == (30, False)
    assert nearest_frame_index(1.01, 30.0, 300) == (30, False)   # 30.3 -> 30
    assert nearest_frame_index(1.02, 30.0, 300) == (31, False)   # 30.6 -> 31


def test_nearest_frame_index_clamps_and_flags_out_of_range():
    index, out_of_range = nearest_frame_index(100.0, 30.0, 300)
    assert index == 299
    assert out_of_range is True


def test_nearest_frame_index_tolerates_one_frame_of_clamping():
    # Exactly one frame past the end is rounding slack, not a real gap.
    assert nearest_frame_index(300 / 30.0, 30.0, 300) == (299, False)


def test_nearest_frame_index_handles_unreadable_timing():
    assert nearest_frame_index(1.0, 0.0, 300) == (0, True)
    assert nearest_frame_index(1.0, 30.0, 0) == (0, True)


# ------------------------------------------------------------ identical input

def test_identical_streams_produce_no_warnings():
    plan = build_alignment(timing(), timing("generated"))
    assert plan.has_warnings is False
    assert plan.sample_fps == pytest.approx(30.0)
    assert plan.n_samples == 300
    assert plan.timestamps[0] == pytest.approx(0.0)
    assert plan.real_indices[:3] == (0, 1, 2)
    assert plan.gen_indices == plan.real_indices
    assert not any(plan.out_of_range)


def test_window_stops_at_the_last_frame_not_the_nominal_duration():
    """A 300-frame 30 fps clip plays for 10.000 s but ends at frame 299 = 9.967 s."""
    plan = build_alignment(timing(fps=30.0, frames=300), timing("generated", fps=30.0, frames=300))
    assert plan.real.duration_sec == pytest.approx(10.0)
    assert plan.window_end_sec == pytest.approx(299 / 30)
    assert plan.n_samples == 300           # one sample per real frame, no phantom tail
    assert plan.real_indices[-1] == 299    # the last sample is the last frame
    assert len(set(plan.real_indices)) == 300  # and no frame is sampled twice


def test_plan_timestamps_follow_the_sample_rate():
    plan = build_alignment(timing(fps=10.0, frames=30), timing("generated", fps=10.0, frames=30))
    assert plan.sample_fps == pytest.approx(10.0)
    assert plan.timestamps[5] == pytest.approx(0.5)


# -------------------------------------------------------------- mismatches

def test_frame_rate_mismatch_is_warned_and_resampled_to_the_slower_rate():
    plan = build_alignment(timing(fps=30.0, frames=300), timing("generated", fps=25.0, frames=250))
    assert plan.has_warnings is True
    assert any("frame rates differ" in m for m in messages(plan, "warning"))
    assert plan.sample_fps == pytest.approx(25.0)


def test_duration_mismatch_is_warned_and_window_is_intersected():
    real = timing(fps=30.0, frames=300)            # 10.0 s
    gen = timing("generated", fps=30.0, frames=150)  # 5.0 s
    plan = build_alignment(real, gen)
    assert any("durations differ" in m for m in messages(plan, "warning"))
    # The window ends at the generated stream's LAST FRAME (149/30 s), not at
    # its nominal 5.000 s duration.
    assert plan.window_end_sec == pytest.approx(149 / 30)
    assert plan.timestamps[-1] <= 5.0


def test_resolution_mismatch_warns_and_points_at_the_normalised_column():
    plan = build_alignment(timing(), timing("generated", width=960, height=540))
    warning = " ".join(messages(plan, "warning"))
    assert "resolutions differ" in warning
    assert "center_distance_norm" in warning
    assert plan.resolutions_differ is True


def test_frame_count_mismatch_is_reported():
    plan = build_alignment(timing(fps=30.0, frames=300), timing("generated", fps=30.0, frames=301))
    assert any("frame counts differ" in m for m in messages(plan))


def test_unreadable_timing_is_an_error():
    plan = build_alignment(timing(), timing("generated", fps=0.0, frames=0))
    assert any(f.level == "error" for f in plan.findings)


# ------------------------------------------------------------------- offset

def test_positive_offset_shifts_the_generated_stream_forward():
    plan = build_alignment(timing(fps=10.0, frames=100), timing("generated", fps=10.0, frames=100), offset_sec=1.0)
    # Real t=0 is compared against generated t=1.0 -> frame 10.
    assert plan.real_indices[0] == 0
    assert plan.gen_indices[0] == 10
    # Generated runs out 1 s early: its last frame (9.9 s) maps back to real t=8.9 s.
    assert plan.window_end_sec == pytest.approx(8.9)


def test_negative_offset_starts_the_window_later():
    plan = build_alignment(timing(fps=10.0, frames=100), timing("generated", fps=10.0, frames=100), offset_sec=-1.0)
    assert plan.window_start_sec == pytest.approx(1.0)
    assert plan.real_indices[0] == 10
    assert plan.gen_indices[0] == 0


def test_offset_is_recorded_in_the_findings():
    plan = build_alignment(timing(), timing("generated"), offset_sec=0.5)
    assert any("offset" in m for m in messages(plan))
    assert plan.offset_sec == pytest.approx(0.5)


def test_offset_beyond_both_durations_leaves_nothing_to_compare():
    plan = build_alignment(timing(fps=30.0, frames=300), timing("generated", fps=30.0, frames=300), offset_sec=99.0)
    assert plan.n_samples == 0
    assert any(f.level == "error" for f in plan.findings)
    assert any("no overlapping time window" in m for m in messages(plan, "error"))


# ------------------------------------------------------- sampling controls

def test_explicit_sample_fps_overrides_the_native_rates():
    plan = build_alignment(timing(fps=30.0, frames=300), timing("generated", fps=30.0, frames=300), sample_fps=2.0)
    assert plan.sample_fps == pytest.approx(2.0)
    assert plan.n_samples == 20  # every 0.5 s from 0.0 to 9.5 s
    assert any("subsampled" in m for m in messages(plan, "info"))


def test_sample_fps_above_native_rate_is_warned_as_frame_repetition():
    plan = build_alignment(timing(fps=5.0, frames=50), timing("generated", fps=5.0, frames=50), sample_fps=20.0)
    assert any("repeated across samples" in m for m in messages(plan, "warning"))


def test_max_seconds_caps_the_window():
    plan = build_alignment(timing(fps=10.0, frames=600), timing("generated", fps=10.0, frames=600), max_seconds=2.0)
    assert plan.window_end_sec == pytest.approx(2.0)
    assert plan.n_samples == 21
    assert any("capped at 2" in m for m in messages(plan, "info"))


def test_sample_cap_is_enforced():
    plan = build_alignment(
        timing(fps=30.0, frames=300000), timing("generated", fps=30.0, frames=300000),
        max_samples=100,
    )
    assert plan.n_samples == 100
    assert any("capped at 100" in m for m in messages(plan, "warning"))


def test_plan_serialises_for_the_manifest():
    plan = build_alignment(timing(), timing("generated", width=960, height=540))
    payload = plan.as_dict()
    assert payload["sample_fps"] == pytest.approx(30.0)
    assert payload["real"]["width"] == 1920
    assert payload["resolutions_differ"] is True
    assert any(f["level"] == "warning" for f in payload["findings"])


def test_single_frame_clips_yield_exactly_one_sample():
    """A zero-length window is one sample, not an empty comparison."""
    plan = build_alignment(timing(fps=10.0, frames=1), timing("generated", fps=10.0, frames=1))
    assert plan.n_samples == 1
    assert plan.real_indices == (0,)
    assert plan.gen_indices == (0,)
    assert not any(f.level == "error" for f in plan.findings)
