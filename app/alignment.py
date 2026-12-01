"""Time correspondence between the real and the generated stream.

Pure module -- stdlib only.

Two videos of "the same" scene are rarely frame-for-frame comparable: frame
rates differ, durations differ, one may start a moment earlier. Comparing them
by frame *index* silently compares different moments in time, which would make
every downstream metric meaningless. So instead:

1. A single evaluation timebase is built at ``sample_fps`` over the part of the
   timeline both streams actually cover.
2. Each sample timestamp is mapped to the **nearest frame** of each stream.
3. Every assumption that had to be made is returned as an explicit finding, so
   a mismatch shows up in the UI instead of being absorbed into the averages.

Preconditions (not verified by this module -- see :data:`TIMING_PRECONDITIONS`):
frame timestamps are derived as ``index / fps``, which is only correct for
**constant frame rate** streams, and the two streams are assumed to be
**already synchronised** (t=0 is the same instant in both, up to the constant
``offset_sec``). Variable-frame-rate files and clock drift are not detected.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

Level = Literal["info", "warning", "error"]

#: Assumptions the time correspondence rests on. Shown in the UI, written to
#: the manifest, and documented in the README. They are **not** checked.
TIMING_PRECONDITIONS: tuple[str, ...] = (
    "Both videos are constant frame rate (CFR): frame i is taken to sit at i / fps. "
    "Variable frame rate (VFR) input is not detected and would mis-pair frames.",
    "Both videos are already synchronised: t=0 is the same instant in both streams, "
    "up to the constant time offset entered here. Clock drift is not corrected.",
    "The container-reported fps and frame count are trusted as-is (OpenCV metadata).",
)


@dataclass(frozen=True)
class Finding:
    level: Level
    message: str

    def __str__(self) -> str:
        icon = {"info": "i", "warning": "!", "error": "x"}[self.level]
        return f"[{icon}] {self.message}"


@dataclass(frozen=True)
class StreamTiming:
    """Timing facts about one input stream (filled in by :mod:`app.media`)."""

    label: str
    fps: float
    frame_count: int
    duration_sec: float
    width: int
    height: int

    @property
    def is_valid(self) -> bool:
        return self.fps > 0 and self.frame_count > 0

    @property
    def last_frame_sec(self) -> float:
        """Timestamp of the final frame.

        This, not ``duration_sec``, bounds the sampleable range: a 300-frame
        30 fps clip *plays* for 10.000 s but its last frame sits at 9.967 s.
        Sampling up to the duration would append one phantom sample that just
        repeats the final frame.
        """
        if self.fps > 0 and self.frame_count > 0:
            return (self.frame_count - 1) / self.fps
        return max(0.0, self.duration_sec)

    def as_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "fps": self.fps,
            "frame_count": self.frame_count,
            "duration_sec": self.duration_sec,
            "width": self.width,
            "height": self.height,
        }


@dataclass(frozen=True)
class AlignmentPlan:
    """The sampling plan plus the record of how it was derived."""

    sample_fps: float
    timestamps: tuple[float, ...]
    real_indices: tuple[int, ...]
    gen_indices: tuple[int, ...]
    #: Per-sample flag: True when a stream had no frame at that timestamp.
    out_of_range: tuple[bool, ...]
    window_start_sec: float
    window_end_sec: float
    offset_sec: float
    real: StreamTiming
    gen: StreamTiming
    findings: tuple[Finding, ...] = ()
    truncated_sec: float = 0.0

    @property
    def n_samples(self) -> int:
        return len(self.timestamps)

    @property
    def has_warnings(self) -> bool:
        return any(f.level in ("warning", "error") for f in self.findings)

    @property
    def resolutions_differ(self) -> bool:
        return (self.real.width, self.real.height) != (self.gen.width, self.gen.height)

    def as_dict(self) -> dict[str, Any]:
        return {
            "sample_fps": self.sample_fps,
            "n_samples": self.n_samples,
            "window_start_sec": self.window_start_sec,
            "window_end_sec": self.window_end_sec,
            "offset_sec": self.offset_sec,
            "truncated_sec": self.truncated_sec,
            "real": self.real.as_dict(),
            "gen": self.gen.as_dict(),
            "resolutions_differ": self.resolutions_differ,
            "geometry_comparable": not self.resolutions_differ,
            "preconditions": list(TIMING_PRECONDITIONS),
            "findings": [{"level": f.level, "message": f.message} for f in self.findings],
        }


def nearest_frame_index(timestamp_sec: float, fps: float, frame_count: int) -> tuple[int, bool]:
    """Nearest frame index for a timestamp. Returns ``(index, out_of_range)``.

    The index is always clamped into ``[0, frame_count - 1]``; the flag says
    whether clamping had to move it by more than one frame, i.e. the stream
    genuinely does not cover that moment.
    """
    if fps <= 0 or frame_count <= 0:
        return 0, True
    raw = round(timestamp_sec * fps)
    clamped = max(0, min(frame_count - 1, raw))
    return clamped, abs(raw - clamped) > 1


def build_alignment(
    real: StreamTiming,
    gen: StreamTiming,
    *,
    sample_fps: float | None = None,
    offset_sec: float = 0.0,
    max_seconds: float = 0.0,
    fps_tolerance: float = 0.01,
    duration_tolerance_sec: float = 0.20,
    max_samples: int = 100_000,
) -> AlignmentPlan:
    """Build the common evaluation timebase and check the two streams agree.

    ``offset_sec`` shifts the *generated* stream: the frame compared against
    real-time ``t`` is the generated frame nearest ``t + offset_sec``. A
    positive offset therefore means the generated video lags the real one.
    """
    findings: list[Finding] = []

    if not real.is_valid:
        findings.append(Finding("error", f"{real.label}: unreadable timing (fps={real.fps}, frames={real.frame_count})"))
    if not gen.is_valid:
        findings.append(Finding("error", f"{gen.label}: unreadable timing (fps={gen.fps}, frames={gen.frame_count})"))

    # ---- frame rate ----
    if real.fps > 0 and gen.fps > 0 and abs(real.fps - gen.fps) > fps_tolerance:
        findings.append(
            Finding(
                "warning",
                f"frame rates differ: {real.label}={real.fps:.3f} fps, "
                f"{gen.label}={gen.fps:.3f} fps. Comparison runs on a resampled "
                f"common timebase, not frame-by-frame.",
            )
        )

    # ---- duration ----
    if abs(real.duration_sec - gen.duration_sec) > duration_tolerance_sec:
        findings.append(
            Finding(
                "warning",
                f"durations differ by {abs(real.duration_sec - gen.duration_sec):.3f} s "
                f"({real.label}={real.duration_sec:.3f} s, {gen.label}={gen.duration_sec:.3f} s). "
                f"Only the overlapping window is evaluated.",
            )
        )

    # ---- frame count ----
    if real.frame_count != gen.frame_count:
        findings.append(
            Finding(
                "info",
                f"frame counts differ: {real.label}={real.frame_count}, {gen.label}={gen.frame_count}.",
            )
        )

    # ---- resolution ----
    if (real.width, real.height) != (gen.width, gen.height):
        findings.append(
            Finding(
                "warning",
                f"resolutions differ: {real.label}={real.width}x{real.height}, "
                f"{gen.label}={gen.width}x{gen.height}. Geometric metrics (IoU, centre offsets, "
                f"center_distance_norm, box matching) are disabled for this pair: boxes from "
                f"different rasters are not compared or rescaled. Only detection presence and "
                f"confidence are evaluated.",
            )
        )

    # ---- sampling rate ----
    fps_candidates = [f for f in (real.fps, gen.fps) if f > 0]
    if sample_fps and sample_fps > 0:
        chosen_fps = float(sample_fps)
    elif fps_candidates:
        chosen_fps = float(min(fps_candidates))
    else:
        chosen_fps = 1.0
        findings.append(Finding("error", "no usable frame rate on either stream; defaulting to 1 fps"))

    for stream in (real, gen):
        if stream.fps > 0 and chosen_fps < stream.fps - 1e-6:
            findings.append(
                Finding(
                    "info",
                    f"{stream.label} is subsampled: {chosen_fps:.3f} of {stream.fps:.3f} fps "
                    f"({chosen_fps / stream.fps * 100:.0f}% of frames evaluated).",
                )
            )
        elif stream.fps > 0 and chosen_fps > stream.fps + 1e-6:
            findings.append(
                Finding(
                    "warning",
                    f"sample rate {chosen_fps:.3f} fps exceeds {stream.label}'s {stream.fps:.3f} fps; "
                    f"its frames will be repeated across samples.",
                )
            )

    # ---- overlapping window (in real-stream time) ----
    start = max(0.0, -offset_sec)
    end = min(real.last_frame_sec, gen.last_frame_sec - offset_sec)

    if offset_sec != 0.0:
        findings.append(
            Finding("info", f"time offset {offset_sec:+.3f} s applied to {gen.label}.")
        )

    truncated = max(0.0, max(real.last_frame_sec, gen.last_frame_sec) - max(0.0, end - start))

    # A zero-length window is legitimate -- it is exactly one sample, which is
    # what a single-frame clip (or a one-instant overlap) should produce. Only a
    # window that runs backwards means there is genuinely nothing to compare.
    if end < start:
        findings.append(
            Finding(
                "error",
                "the two streams have no overlapping time window with this offset; "
                "nothing can be compared.",
            )
        )
        return AlignmentPlan(
            sample_fps=chosen_fps,
            timestamps=(),
            real_indices=(),
            gen_indices=(),
            out_of_range=(),
            window_start_sec=start,
            window_end_sec=start,
            offset_sec=offset_sec,
            real=real,
            gen=gen,
            findings=tuple(findings),
            truncated_sec=truncated,
        )

    if max_seconds and max_seconds > 0:
        capped_end = min(end, start + max_seconds)
        if capped_end < end:
            findings.append(
                Finding(
                    "info",
                    f"evaluation capped at {max_seconds:g} s (window was {end - start:.3f} s).",
                )
            )
            end = capped_end

    step = 1.0 / chosen_fps
    # The epsilon keeps a window that is an exact multiple of the step from
    # losing its final sample to binary floating-point error.
    n = int((end - start) / step + 1e-9) + 1
    if n > max_samples:
        n = max_samples
        findings.append(
            Finding("warning", f"sample count capped at {max_samples} ({max_samples * step:.1f} s).")
        )

    timestamps: list[float] = []
    real_idx: list[int] = []
    gen_idx: list[int] = []
    oor: list[bool] = []
    for i in range(n):
        t = start + i * step
        ri, r_oor = nearest_frame_index(t, real.fps, real.frame_count)
        gi, g_oor = nearest_frame_index(t + offset_sec, gen.fps, gen.frame_count)
        timestamps.append(t)
        real_idx.append(ri)
        gen_idx.append(gi)
        oor.append(r_oor or g_oor)

    n_oor = sum(oor)
    if n_oor:
        findings.append(
            Finding("warning", f"{n_oor} of {n} samples fall outside one stream and are excluded.")
        )

    findings.append(
        Finding(
            "info",
            f"{n} sample(s) at {chosen_fps:.3f} fps over t=[{start:.3f}, {end:.3f}] s "
            f"of {real.label}'s timeline.",
        )
    )

    return AlignmentPlan(
        sample_fps=chosen_fps,
        timestamps=tuple(timestamps),
        real_indices=tuple(real_idx),
        gen_indices=tuple(gen_idx),
        out_of_range=tuple(oor),
        window_start_sec=start,
        window_end_sec=end,
        offset_sec=offset_sec,
        real=real,
        gen=gen,
        findings=tuple(findings),
        truncated_sec=truncated,
    )
