"""Orchestration: inputs -> cached inference -> evaluation -> exports.

This is the whole application logic. It is driven by plain arguments and
returns plain objects, so it can be exercised from a script or a test without
Gradio; :mod:`app.ui` only marshals widgets onto these calls.

Raw detections are cached **per video frame index** at the fixed raw score
floor. Consequences:

* moving the confidence or IoU slider re-evaluates from cache in milliseconds,
  with no second forward pass and no risk of the numbers shifting;
* changing the time offset re-uses every frame already seen and runs inference
  only on the handful of newly-needed frames.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from .alignment import AlignmentPlan, Finding, build_alignment
from .config import EvalConfig, InferenceConfig, build_manifest
from .detector import PersonDetector
from .evaluator import (
    DetectionStatus,
    FrameEvaluation,
    SequenceSummary,
    evaluate_frame_pair,
    summarize,
)
from .media import (
    COLOR_GEN_BGR,
    COLOR_REAL_BGR,
    AnnotatedVideoWriter,
    MediaInfo,
    add_banner,
    draw_counterpart,
    draw_detections,
    iter_frames_at,
    placeholder_frame,
    probe,
    read_image_rgb,
    side_by_side,
)
from .metrics import Detection, filter_detections
from .report import (
    make_run_dir,
    write_detections_csv,
    write_frames_csv,
    write_manifest,
    write_summary_csv,
)

logger = logging.getLogger(__name__)

REAL_LABEL = "real"
GEN_LABEL = "generated"
Progress = Callable[..., Any] | None


def _tick(progress: Progress, fraction: float, message: str = "") -> None:
    if progress is None:
        return
    try:
        progress(min(max(fraction, 0.0), 1.0), desc=message)
    except TypeError:
        try:
            progress(min(max(fraction, 0.0), 1.0))
        except Exception:
            pass
    except Exception:
        pass


# --------------------------------------------------------------------------
# Cached inference per stream
# --------------------------------------------------------------------------

@dataclass
class StreamRun:
    """One input stream plus its threshold-independent raw detections.

    ``detections[frame_index]`` is ``None`` when that frame could not be
    decoded, which the evaluator turns into an excluded sample rather than a
    silent zero-detection frame.
    """

    label: str
    media: MediaInfo
    detections: dict[int, list[Detection] | None] = field(default_factory=dict)

    def missing(self, indices: Sequence[int]) -> list[int]:
        return sorted({i for i in indices if i not in self.detections})

    def get(self, index: int) -> list[Detection] | None:
        return self.detections.get(index)


def ensure_detections(
    stream: StreamRun,
    detector: PersonDetector,
    indices: Sequence[int],
    *,
    progress: Progress = None,
    progress_span: tuple[float, float] = (0.0, 1.0),
    progress_label: str = "detecting",
) -> int:
    """Run inference on exactly the requested frames that are not cached yet."""
    todo = stream.missing(indices)
    if not todo:
        return 0

    t_start = time.perf_counter()
    model_sec = 0.0
    lo, hi = progress_span
    batch_size = max(1, detector.cfg.batch_size)
    buffer_frames: list[np.ndarray] = []
    buffer_indices: list[int] = []
    done = 0

    def flush() -> None:
        nonlocal done
        if not buffer_frames:
            return
        nonlocal model_sec
        t0 = time.perf_counter()
        results = detector.detect_batch(buffer_frames)
        model_sec += time.perf_counter() - t0
        for frame_index, dets in zip(buffer_indices, results):
            stream.detections[frame_index] = dets
        done += len(buffer_frames)
        buffer_frames.clear()
        buffer_indices.clear()
        _tick(progress, lo + (hi - lo) * done / len(todo), f"{progress_label} ({done}/{len(todo)})")

    if stream.media.kind == "image":
        frame = read_image_rgb(stream.media.path)
        t0 = time.perf_counter()
        stream.detections[0] = detector.detect(frame)
        model_sec = time.perf_counter() - t0
        _tick(progress, hi, progress_label)
        _log_inference(stream, detector, 1, model_sec, time.perf_counter() - t_start)
        return 1

    for frame_index, frame in zip(todo, iter_frames_at(stream.media.path, todo)):
        if frame is None:
            stream.detections[frame_index] = None
            continue
        buffer_frames.append(frame)
        buffer_indices.append(frame_index)
        if len(buffer_frames) >= batch_size:
            flush()
    flush()
    _log_inference(stream, detector, len(todo), model_sec, time.perf_counter() - t_start)
    return len(todo)


def _log_inference(stream: "StreamRun", detector: PersonDetector, n: int, model_sec: float, total_sec: float) -> None:
    """One line per inference pass: which device, how many frames, model vs total time.

    ``model`` is the detector call (pre-processing, forward pass, post-processing);
    ``total`` adds frame decoding and scheduling -- the gap between the two is the
    part a faster GPU would not remove.
    """
    logger.info(
        "inference %s '%s': %d frame(s) on %s in %.2fs total, model %.2fs (%.1f ms/frame)",
        stream.label, stream.media.name, n, getattr(detector, "device", "?"),
        total_sec, model_sec, 1000.0 * model_sec / max(1, n),
    )


# --------------------------------------------------------------------------
# Runs
# --------------------------------------------------------------------------

@dataclass
class ComparisonRun:
    """Everything needed to (re-)evaluate a real/generated pair without inference."""

    real: StreamRun
    gen: StreamRun
    plan: AlignmentPlan
    inference_cfg: InferenceConfig
    eval_cfg: EvalConfig
    resolved: dict[str, Any]
    messages: list[str] = field(default_factory=list)

    @property
    def kind(self) -> str:
        return self.real.media.kind


@dataclass
class SingleRun:
    """A single stream analysed on its own (requirement 1-3, no comparison)."""

    stream: StreamRun
    timestamps: tuple[float, ...]
    frame_indices: tuple[int, ...]
    inference_cfg: InferenceConfig
    eval_cfg: EvalConfig
    resolved: dict[str, Any]
    messages: list[str] = field(default_factory=list)


def _still_image_plan(real: MediaInfo, gen: MediaInfo) -> AlignmentPlan:
    """A one-sample plan for a still-image pair (no time axis to reconcile)."""
    findings = [
        Finding("info", "Both inputs are still images: a single sample is compared and no time correspondence applies."),
    ]
    if (real.width, real.height) != (gen.width, gen.height):
        findings.append(
            Finding(
                "warning",
                f"resolutions differ: real={real.width}x{real.height}, generated={gen.width}x{gen.height}. "
                f"Geometric metrics (IoU, centre offsets, center_distance_norm) are disabled; "
                f"only detection presence and confidence are compared.",
            )
        )
    return AlignmentPlan(
        sample_fps=1.0,
        timestamps=(0.0,),
        real_indices=(0,),
        gen_indices=(0,),
        out_of_range=(False,),
        window_start_sec=0.0,
        window_end_sec=0.0,
        offset_sec=0.0,
        real=real.timing(REAL_LABEL),
        gen=gen.timing(GEN_LABEL),
        findings=tuple(findings),
    )


def prepare_comparison(
    real_path: str | Path,
    gen_path: str | Path,
    detector: PersonDetector,
    eval_cfg: EvalConfig,
    *,
    progress: Progress = None,
) -> ComparisonRun:
    """Probe both inputs, check their time correspondence, run inference."""
    _tick(progress, 0.02, "probing inputs")
    real_info = probe(real_path)
    gen_info = probe(gen_path)

    if real_info.kind != gen_info.kind:
        article = {"image": "an image", "video": "a video"}
        raise ValueError(
            f"cannot compare {article[real_info.kind]} against {article[gen_info.kind]}; "
            f"upload two images or two videos."
        )

    if real_info.kind == "image":
        plan = _still_image_plan(real_info, gen_info)
    else:
        plan = build_alignment(
            real_info.timing(REAL_LABEL),
            gen_info.timing(GEN_LABEL),
            sample_fps=eval_cfg.sample_fps,
            offset_sec=eval_cfg.offset_sec,
            max_seconds=eval_cfg.max_seconds,
            fps_tolerance=eval_cfg.fps_tolerance,
            duration_tolerance_sec=eval_cfg.duration_tolerance_sec,
        )

    real_stream = StreamRun(label=REAL_LABEL, media=real_info)
    gen_stream = StreamRun(label=GEN_LABEL, media=gen_info)

    if plan.n_samples == 0:
        return ComparisonRun(
            real=real_stream, gen=gen_stream, plan=plan,
            inference_cfg=detector.cfg, eval_cfg=eval_cfg,
            resolved=detector.resolved_info(),
            messages=["No overlapping time window — nothing was compared."],
        )

    _tick(progress, 0.05, "running detection on the real stream")
    ensure_detections(
        real_stream, detector, plan.real_indices,
        progress=progress, progress_span=(0.05, 0.5), progress_label="real stream",
    )
    _tick(progress, 0.5, "running detection on the generated stream")
    ensure_detections(
        gen_stream, detector, plan.gen_indices,
        progress=progress, progress_span=(0.5, 0.95), progress_label="generated stream",
    )

    return ComparisonRun(
        real=real_stream, gen=gen_stream, plan=plan,
        inference_cfg=detector.cfg, eval_cfg=eval_cfg,
        resolved=detector.resolved_info(),
    )


def realign(
    run: ComparisonRun,
    detector: PersonDetector,
    eval_cfg: EvalConfig,
    *,
    progress: Progress = None,
) -> ComparisonRun:
    """Rebuild the sampling plan (new offset / fps / window) re-using the cache."""
    if run.kind == "image":
        return ComparisonRun(
            real=run.real, gen=run.gen, plan=run.plan,
            inference_cfg=run.inference_cfg, eval_cfg=eval_cfg,
            resolved=run.resolved, messages=list(run.messages),
        )
    plan = build_alignment(
        run.real.media.timing(REAL_LABEL),
        run.gen.media.timing(GEN_LABEL),
        sample_fps=eval_cfg.sample_fps,
        offset_sec=eval_cfg.offset_sec,
        max_seconds=eval_cfg.max_seconds,
        fps_tolerance=eval_cfg.fps_tolerance,
        duration_tolerance_sec=eval_cfg.duration_tolerance_sec,
    )
    new_real = len(run.real.missing(plan.real_indices))
    new_gen = len(run.gen.missing(plan.gen_indices))
    if new_real or new_gen:
        _tick(progress, 0.1, f"detecting {new_real + new_gen} newly-needed frames")
        ensure_detections(run.real, detector, plan.real_indices, progress=progress, progress_span=(0.1, 0.55))
        ensure_detections(run.gen, detector, plan.gen_indices, progress=progress, progress_span=(0.55, 0.95))
    return ComparisonRun(
        real=run.real, gen=run.gen, plan=plan,
        inference_cfg=run.inference_cfg, eval_cfg=eval_cfg,
        resolved=run.resolved, messages=list(run.messages),
    )


def prepare_single(
    path: str | Path,
    detector: PersonDetector,
    eval_cfg: EvalConfig,
    *,
    progress: Progress = None,
) -> SingleRun:
    """Probe one input and run inference over its sampled frames."""
    _tick(progress, 0.02, "probing input")
    info = probe(path)
    stream = StreamRun(label=REAL_LABEL, media=info)
    messages: list[str] = []

    if info.kind == "image":
        timestamps, indices = (0.0,), (0,)
    else:
        plan = build_alignment(
            info.timing("input"), info.timing("input"),
            sample_fps=eval_cfg.sample_fps,
            offset_sec=0.0,
            max_seconds=eval_cfg.max_seconds,
        )
        timestamps, indices = plan.timestamps, plan.real_indices
        messages += [str(f) for f in plan.findings if f.level != "info"]

    _tick(progress, 0.05, "running detection")
    ensure_detections(
        stream, detector, indices,
        progress=progress, progress_span=(0.05, 0.95), progress_label="detecting",
    )
    return SingleRun(
        stream=stream, timestamps=tuple(timestamps), frame_indices=tuple(indices),
        inference_cfg=detector.cfg, eval_cfg=eval_cfg,
        resolved=detector.resolved_info(), messages=messages,
    )


# --------------------------------------------------------------------------
# Evaluation (no inference -- pure re-read of the cache)
# --------------------------------------------------------------------------

@dataclass
class ComparisonResult:
    frames: list[FrameEvaluation]
    summary: SequenceSummary
    eval_cfg: EvalConfig
    real_filtered: list[list[Detection]]
    gen_filtered: list[list[Detection]]


def evaluate_comparison(run: ComparisonRun, eval_cfg: EvalConfig) -> ComparisonResult:
    """Apply the user thresholds to the cached detections and score each sample."""
    plan = run.plan
    frame_size = (float(run.real.media.width), float(run.real.media.height))
    # Requirement: never compare boxes across different rasters.
    geometry_comparable = not plan.resolutions_differ
    frames: list[FrameEvaluation] = []
    real_filtered: list[list[Detection]] = []
    gen_filtered: list[list[Detection]] = []

    for i, timestamp in enumerate(plan.timestamps):
        real_index = plan.real_indices[i]
        gen_index = plan.gen_indices[i]
        raw_real = run.real.get(real_index)
        raw_gen = run.gen.get(gen_index)

        undecodable = raw_real is None or raw_gen is None
        dets_real = filter_detections(
            raw_real or [], score_threshold=eval_cfg.score_threshold,
            label=run.inference_cfg.target_class,
        )
        dets_gen = filter_detections(
            raw_gen or [], score_threshold=eval_cfg.score_threshold,
            label=run.inference_cfg.target_class,
        )
        real_filtered.append(dets_real)
        gen_filtered.append(dets_gen)

        frames.append(
            evaluate_frame_pair(
                dets_real, dets_gen,
                sample_index=i,
                timestamp_sec=timestamp,
                iou_threshold=eval_cfg.iou_match_threshold,
                frame_size=frame_size,
                real_frame_index=real_index,
                gen_frame_index=gen_index,
                out_of_range=bool(plan.out_of_range[i]) or undecodable,
                geometry_comparable=geometry_comparable,
            )
        )

    return ComparisonResult(
        frames=frames,
        summary=summarize(frames),
        eval_cfg=eval_cfg,
        real_filtered=real_filtered,
        gen_filtered=gen_filtered,
    )


@dataclass
class SingleResult:
    timestamps: tuple[float, ...]
    frame_indices: tuple[int, ...]
    detections: list[list[Detection]]
    eval_cfg: EvalConfig

    @property
    def n_frames_with_person(self) -> int:
        return sum(1 for d in self.detections if d)

    @property
    def total_detections(self) -> int:
        return sum(len(d) for d in self.detections)


def evaluate_single(run: SingleRun, eval_cfg: EvalConfig) -> SingleResult:
    """Apply the confidence threshold to one stream's cached detections."""
    detections = [
        filter_detections(
            run.stream.get(index) or [],
            score_threshold=eval_cfg.score_threshold,
            label=run.inference_cfg.target_class,
        )
        for index in run.frame_indices
    ]
    return SingleResult(
        timestamps=run.timestamps,
        frame_indices=run.frame_indices,
        detections=detections,
        eval_cfg=eval_cfg,
    )


# --------------------------------------------------------------------------
# Manifests
# --------------------------------------------------------------------------

def comparison_manifest(run: ComparisonRun, result: ComparisonResult) -> dict[str, Any]:
    return build_manifest(
        run.inference_cfg,
        result.eval_cfg,
        inputs={
            "real": run.real.media.as_dict(),
            "generated": run.gen.media.as_dict(),
        },
        resolved=run.resolved,
        extra={
            "mode": "comparison",
            "alignment": run.plan.as_dict(),
            "summary": result.summary.as_dict(),
        },
    )


def single_manifest(run: SingleRun, result: SingleResult) -> dict[str, Any]:
    return build_manifest(
        run.inference_cfg,
        result.eval_cfg,
        inputs={"input": run.stream.media.as_dict()},
        resolved=run.resolved,
        extra={
            "mode": "single",
            "n_samples": len(result.timestamps),
            "frames_with_person": result.n_frames_with_person,
            "total_detections": result.total_detections,
        },
    )


# --------------------------------------------------------------------------
# Rendering & export
# --------------------------------------------------------------------------

def _status_caption(frame: FrameEvaluation, *, single_target_mode: bool = True) -> str:
    if frame.status is DetectionStatus.NEITHER:
        return "no person in either stream — excluded"
    if frame.status is DetectionStatus.OUT_OF_RANGE:
        return "no counterpart frame — excluded"
    # No ground truth: describe the disagreement, do not call it a miss / FP.
    if frame.status is DetectionStatus.REAL_ONLY:
        return "detected in real only"
    if frame.status is DetectionStatus.GEN_ONLY:
        return "detected in generated only"
    if single_target_mode:
        st = frame.single_target
        if st is None:
            return f"ambiguous: {frame.n_real} real / {frame.n_gen} generated detections"
        if st.iou is None:
            return f"single target | geometry n/a (resolution differs) | dconf {st.conf_diff:+.3f}"
        return (
            f"single target | IoU {st.iou:.3f} | dc {st.center_distance:.1f}px "
            f"| dconf {st.conf_diff:+.3f}"
        )
    if not frame.geometry_comparable:
        return "both detected | geometry n/a (resolution differs)"
    if frame.primary is None:
        return "both detected, no box match"
    p = frame.primary
    return f"IoU {p.iou:.3f} | dc {p.center_distance:.1f}px | dconf {p.conf_diff:+.3f}"


def render_comparison_frame(
    real_rgb: np.ndarray | None,
    gen_rgb: np.ndarray | None,
    dets_real: Sequence[Detection],
    dets_gen: Sequence[Detection],
    frame: FrameEvaluation,
    *,
    fallback_size: tuple[int, int],
    overlay_counterpart: bool = True,
    single_target_mode: bool = True,
) -> np.ndarray:
    """One side-by-side comparison frame with boxes, captions and metrics."""
    width, height = fallback_size
    left = real_rgb if real_rgb is not None else placeholder_frame(width, height, "no frame")
    right = gen_rgb if gen_rgb is not None else placeholder_frame(width, height, "no frame")

    left = draw_detections(left, dets_real, color_bgr=COLOR_REAL_BGR, prefix="person")
    right = draw_detections(right, dets_gen, color_bgr=COLOR_GEN_BGR, prefix="person")

    # Never project one raster's boxes onto another of a different size.
    if overlay_counterpart and frame.geometry_comparable:
        # Thin ghost of the other stream's boxes, so a localisation gap is visible.
        gen_size = (right.shape[1], right.shape[0])
        real_size = (left.shape[1], left.shape[0])
        left = draw_counterpart(
            left, [d.box for d in dets_gen], color_bgr=COLOR_GEN_BGR, from_size=gen_size
        )
        right = draw_counterpart(
            right, [d.box for d in dets_real], color_bgr=COLOR_REAL_BGR, from_size=real_size
        )

    left = add_banner(left, "REAL camera", f"{len(dets_real)} person(s)")
    right = add_banner(right, "NuRec generated", f"{len(dets_gen)} person(s)")
    joined = side_by_side(left, right)
    return add_banner(
        joined,
        f"t={frame.timestamp_sec:6.3f}s  [{frame.status.value}]",
        _status_caption(frame, single_target_mode=single_target_mode),
        height=30,
        color_bgr=(20, 20, 20),
    )


def build_comparison_preview(
    run: ComparisonRun,
    result: ComparisonResult,
    *,
    sample_index: int | None = None,
) -> tuple[np.ndarray | None, int | None]:
    """Render one sample for the side-by-side viewer.

    With no index given, picks the most informative sample: the first genuine
    disagreement, else the first evaluable sample, else the first sample.
    """
    if not result.frames:
        return None, None

    if sample_index is None:
        disagreement = next(
            (
                f.sample_index
                for f in result.frames
                if f.status in (DetectionStatus.REAL_ONLY, DetectionStatus.GEN_ONLY)
                or f.detected_but_unmatched
            ),
            None,
        )
        if disagreement is None:
            disagreement = next((f.sample_index for f in result.frames if f.evaluable), 0)
        sample_index = disagreement

    sample_index = max(0, min(sample_index, len(result.frames) - 1))
    frame = result.frames[sample_index]

    if run.kind == "image":
        real_rgb = read_image_rgb(run.real.media.path)
        gen_rgb = read_image_rgb(run.gen.media.path)
    else:
        real_rgb = next(iter_frames_at(run.real.media.path, [run.plan.real_indices[sample_index]]), None)
        gen_rgb = next(iter_frames_at(run.gen.media.path, [run.plan.gen_indices[sample_index]]), None)

    rendered = render_comparison_frame(
        real_rgb, gen_rgb,
        result.real_filtered[sample_index], result.gen_filtered[sample_index],
        frame,
        fallback_size=(run.real.media.width or 640, run.real.media.height or 360),
        single_target_mode=result.eval_cfg.single_target_mode,
    )
    return rendered, sample_index


def export_comparison(
    run: ComparisonRun,
    result: ComparisonResult,
    *,
    write_video: bool = True,
    run_dir: Path | None = None,
    progress: Progress = None,
) -> tuple[list[Path], Path | None, list[str]]:
    """Write CSVs, the manifest and (optionally) the annotated MP4.

    Returns ``(data_files, video_path, messages)``. The video is encoded
    frame-by-frame as it is rendered, so peak memory does not grow with clip
    length.
    """
    tag = f"compare_{Path(run.real.media.name).stem}_vs_{Path(run.gen.media.name).stem}"
    directory = run_dir or make_run_dir(tag)
    messages: list[str] = []

    files = [
        write_frames_csv(result.frames, directory / "frames.csv"),
        write_summary_csv(result.summary, directory / "summary.csv"),
    ]

    detection_rows: list[tuple[int, float, int | None, str, Sequence[Detection]]] = []
    for i, frame in enumerate(result.frames):
        detection_rows.append((i, frame.timestamp_sec, frame.real_frame_index, REAL_LABEL, result.real_filtered[i]))
        detection_rows.append((i, frame.timestamp_sec, frame.gen_frame_index, GEN_LABEL, result.gen_filtered[i]))
    files.append(write_detections_csv(detection_rows, directory / "detections.csv"))
    files.append(write_manifest(comparison_manifest(run, result), directory / "manifest.json"))

    video_path: Path | None = None
    if write_video and result.frames:
        if run.kind == "image":
            import cv2

            rendered, _ = build_comparison_preview(run, result, sample_index=0)
            if rendered is not None:
                image_path = directory / "comparison.png"
                cv2.imwrite(str(image_path), cv2.cvtColor(rendered, cv2.COLOR_RGB2BGR))
                files.append(image_path)
        else:
            video_path, video_messages = _write_comparison_video(
                run, result, directory / "comparison.mp4", progress=progress
            )
            messages += video_messages

    return files, video_path, messages


def _write_comparison_video(
    run: ComparisonRun,
    result: ComparisonResult,
    out_path: Path,
    *,
    progress: Progress = None,
) -> tuple[Path | None, list[str]]:
    plan = run.plan
    total = len(result.frames)
    fallback = (run.real.media.width or 640, run.real.media.height or 360)

    real_iter = iter_frames_at(run.real.media.path, plan.real_indices)
    gen_iter = iter_frames_at(run.gen.media.path, plan.gen_indices)

    writer = AnnotatedVideoWriter(out_path, fps=plan.sample_fps)
    try:
        for i, (real_rgb, gen_rgb) in enumerate(zip(real_iter, gen_iter)):
            rendered = render_comparison_frame(
                real_rgb, gen_rgb,
                result.real_filtered[i], result.gen_filtered[i],
                result.frames[i],
                fallback_size=fallback,
                single_target_mode=result.eval_cfg.single_target_mode,
            )
            writer.write(rendered)
            if i % 10 == 0:
                _tick(progress, i / max(1, total), f"encoding frame {i + 1}/{total}")
    finally:
        final = writer.close()
    return final, list(writer.messages)


def export_single(
    run: SingleRun,
    result: SingleResult,
    *,
    write_video: bool = True,
    run_dir: Path | None = None,
    progress: Progress = None,
) -> tuple[list[Path], Path | None, np.ndarray | None, list[str]]:
    """Write the detection CSV, manifest and annotated media for one stream."""
    directory = run_dir or make_run_dir(f"single_{Path(run.stream.media.name).stem}")
    messages: list[str] = []
    rows = [
        (i, result.timestamps[i], result.frame_indices[i], REAL_LABEL, dets)
        for i, dets in enumerate(result.detections)
    ]
    files = [
        write_detections_csv(rows, directory / "detections.csv"),
        write_manifest(single_manifest(run, result), directory / "manifest.json"),
    ]

    preview: np.ndarray | None = None
    video_path: Path | None = None

    if run.stream.media.kind == "image":
        import cv2

        frame = read_image_rgb(run.stream.media.path)
        preview = draw_detections(frame, result.detections[0], color_bgr=COLOR_REAL_BGR)
        image_path = directory / "annotated.png"
        cv2.imwrite(str(image_path), cv2.cvtColor(preview, cv2.COLOR_RGB2BGR))
        files.append(image_path)
    elif write_video:
        total = len(result.frame_indices)
        fps = (1.0 / (result.timestamps[1] - result.timestamps[0])) if total > 1 else 1.0
        writer = AnnotatedVideoWriter(directory / "annotated.mp4", fps=fps)
        try:
            for i, frame in enumerate(iter_frames_at(run.stream.media.path, result.frame_indices)):
                if frame is None:
                    continue
                annotated = draw_detections(frame, result.detections[i], color_bgr=COLOR_REAL_BGR)
                annotated = add_banner(
                    annotated,
                    f"t={result.timestamps[i]:6.3f}s",
                    f"{len(result.detections[i])} person(s)",
                    height=30,
                )
                if preview is None and result.detections[i]:
                    preview = annotated
                writer.write(annotated)
                if i % 10 == 0:
                    _tick(progress, i / max(1, total), f"encoding frame {i + 1}/{total}")
        finally:
            video_path = writer.close()
        messages += writer.messages

    return files, video_path, preview, messages
