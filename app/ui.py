"""Gradio front end.

This module is deliberately thin: every widget handler marshals values into an
:mod:`app.pipeline` call and formats what comes back. No metric is computed
here, which is what keeps the evaluation logic testable without a browser.

Large run objects are kept in a module-level store and referenced from
``gr.State`` by key, so Gradio never has to copy a whole detection cache
between events.
"""

from __future__ import annotations

import logging
import uuid
from collections import OrderedDict
from typing import Any

import gradio as gr
import pandas as pd

from . import __version__
from .config import EvalConfig, InferenceConfig, build_manifest
from .detector import PersonDetector, get_detector
from .evaluator import frames_to_rows
from .housekeeping import scheduled_stop
from .media import has_ffmpeg
from .pipeline import (
    ComparisonResult,
    ComparisonRun,
    SingleResult,
    SingleRun,
    build_comparison_preview,
    evaluate_comparison,
    evaluate_single,
    export_comparison,
    export_single,
    prepare_comparison,
    prepare_single,
    realign,
)
from .plots import build_status_figure, build_timeseries_figure, empty_figure
from .report import alignment_markdown, manifest_markdown, summary_markdown

logger = logging.getLogger(__name__)

MAX_TABLE_ROWS = 2000
_STORE_LIMIT = 8
_RUN_STORE: "OrderedDict[str, Any]" = OrderedDict()


def _store(obj: Any) -> str:
    key = uuid.uuid4().hex
    _RUN_STORE[key] = obj
    while len(_RUN_STORE) > _STORE_LIMIT:
        _RUN_STORE.popitem(last=False)
    return key


def _fetch(key: str | None) -> Any | None:
    if not key:
        return None
    return _RUN_STORE.get(key)


# --------------------------------------------------------------------------
# Formatting helpers
# --------------------------------------------------------------------------

def _resolve_path(value: Any) -> str | None:
    """Pull a filesystem path out of whatever a Gradio File component gave us."""
    if value is None:
        return None
    if isinstance(value, str):
        return value or None
    for attribute in ("name", "path"):
        candidate = getattr(value, attribute, None)
        if isinstance(candidate, str) and candidate:
            return candidate
    if isinstance(value, dict):
        for attribute in ("path", "name"):
            candidate = value.get(attribute)
            if isinstance(candidate, str) and candidate:
                return candidate
    return None


def _eval_config(
    score_threshold: float,
    iou_threshold: float,
    sample_fps: float,
    max_seconds: float,
    offset_sec: float,
    single_target_mode: bool = True,
) -> EvalConfig:
    return EvalConfig(
        score_threshold=float(score_threshold),
        iou_match_threshold=float(iou_threshold),
        sample_fps=(float(sample_fps) if sample_fps and float(sample_fps) > 0 else None),
        max_seconds=float(max_seconds or 0.0),
        offset_sec=float(offset_sec or 0.0),
        single_target_mode=bool(single_target_mode),
    )


def _rescore_config(run: ComparisonRun, score_threshold: float, iou_threshold: float,
                    single_target_mode: bool) -> EvalConfig:
    """Thresholds/mode from the widgets; sampling settings from the cached run."""
    return EvalConfig(
        score_threshold=float(score_threshold),
        iou_match_threshold=float(iou_threshold),
        sample_fps=run.eval_cfg.sample_fps,
        max_seconds=run.eval_cfg.max_seconds,
        offset_sec=run.eval_cfg.offset_sec,
        single_target_mode=bool(single_target_mode),
    )


def _frames_dataframe(result: ComparisonResult) -> pd.DataFrame:
    rows = frames_to_rows(result.frames)[:MAX_TABLE_ROWS]
    if not rows:
        return pd.DataFrame(columns=["status"])
    frame = pd.DataFrame(rows)
    for column in frame.columns:
        if frame[column].dtype.kind == "f":
            frame[column] = frame[column].round(4)
    return frame


def _detections_dataframe(result: SingleResult) -> pd.DataFrame:
    rows = []
    for i, dets in enumerate(result.detections):
        if not dets:
            rows.append(
                {
                    "sample": i, "t_sec": round(result.timestamps[i], 3),
                    "frame": result.frame_indices[i], "detection": None,
                    "label": None, "confidence": None, "x1": None, "y1": None, "x2": None, "y2": None,
                    "center_x": None, "center_y": None,
                }
            )
            continue
        for j, det in enumerate(dets):
            cx, cy = det.center
            rows.append(
                {
                    "sample": i, "t_sec": round(result.timestamps[i], 3),
                    "frame": result.frame_indices[i], "detection": j,
                    "label": det.label, "confidence": round(det.score, 4),
                    "x1": round(det.box[0], 1), "y1": round(det.box[1], 1),
                    "x2": round(det.box[2], 1), "y2": round(det.box[3], 1),
                    "center_x": round(cx, 1), "center_y": round(cy, 1),
                }
            )
    return pd.DataFrame(rows[:MAX_TABLE_ROWS])


def _single_summary_markdown(run: SingleRun, result: SingleResult) -> str:
    media = run.stream.media
    n = len(result.detections)
    with_person = result.n_frames_with_person
    rate = (with_person / n * 100) if n else 0.0
    lines = [
        "### Detection summary",
        "",
        f"`{media.name}` — {media.kind}, {media.width}×{media.height}"
        + (f", {media.fps:.3f} fps, {media.frame_count} frames, {media.duration_sec:.3f} s" if media.kind == "video" else ""),
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Samples analysed | {n} |",
        f"| Samples containing a person | {with_person} ({rate:.1f}%) |",
        f"| Total person detections | {result.total_detections} |",
        f"| Confidence threshold | {result.eval_cfg.score_threshold:.2f} |",
        f"| SHA-256 | `{media.sha256[:16]}…` |",
    ]
    if result.detections and result.detections[0]:
        top = max((d.score for dets in result.detections for d in dets), default=None)
        if top is not None:
            lines.append(f"| Highest confidence | {top:.3f} |")
    for message in run.messages:
        lines += ["", f"> {message}"]
    return "\n".join(lines)


EMPTY_TIMESERIES = "Run an evaluation to populate the time series."
EMPTY_STATUS = "Run an evaluation to populate the status timeline."


# --------------------------------------------------------------------------
# Handlers -- comparison
# --------------------------------------------------------------------------

def _run_comparison(
    real_file: Any,
    gen_file: Any,
    score_threshold: float,
    iou_threshold: float,
    sample_fps: float,
    max_seconds: float,
    offset_sec: float,
    normalized_distance: bool,
    single_target_mode: bool,
    state_key: str | None,
    progress: gr.Progress = gr.Progress(),
) -> tuple:
    real_path = _resolve_path(real_file)
    gen_path = _resolve_path(gen_file)
    if not real_path or not gen_path:
        return (
            "⚠ Upload **both** a real-camera file and a generated file (two images, or two videos).",
            "", "", empty_figure(EMPTY_TIMESERIES), empty_figure(EMPTY_STATUS),
            None, pd.DataFrame(), gr.update(), state_key,
        )

    eval_cfg = _eval_config(
        score_threshold, iou_threshold, sample_fps, max_seconds, offset_sec, single_target_mode
    )
    detector = get_detector()

    previous: ComparisonRun | None = _fetch(state_key)
    reuse = (
        isinstance(previous, ComparisonRun)
        and previous.real.media.path == real_path
        and previous.gen.media.path == gen_path
    )
    try:
        if reuse:
            # Same inputs: keep the cached detections and only re-plan the timebase.
            run = realign(previous, detector, eval_cfg, progress=progress)
            note = "Re-used the cached detections for these inputs; only newly-needed frames were run."
        else:
            run = prepare_comparison(real_path, gen_path, detector, eval_cfg, progress=progress)
            note = "Inference complete."
    except Exception as exc:
        logger.exception("comparison failed")
        return (
            f"⛔ **{type(exc).__name__}**: {exc}",
            "", "", empty_figure(EMPTY_TIMESERIES), empty_figure(EMPTY_STATUS),
            None, pd.DataFrame(), gr.update(), state_key,
        )

    result = evaluate_comparison(run, eval_cfg)
    key = _store(run)
    status = _comparison_status(run, result, note)
    preview, index = build_comparison_preview(run, result)
    slider = gr.update(
        maximum=max(1, len(result.frames) - 1),
        value=index or 0,
        interactive=len(result.frames) > 1,
    )
    return (
        status,
        alignment_markdown(run.plan),
        summary_markdown(result.summary, distance_unit="px", single_target_mode=eval_cfg.single_target_mode),
        build_timeseries_figure(
            result.frames,
            score_threshold=eval_cfg.score_threshold,
            iou_threshold=eval_cfg.iou_match_threshold,
            normalized_distance=bool(normalized_distance),
            single_target_mode=eval_cfg.single_target_mode,
        ),
        build_status_figure(result.frames),
        preview,
        _frames_dataframe(result),
        slider,
        key,
    )


def _comparison_status(run: ComparisonRun, result: ComparisonResult, note: str) -> str:
    cached = len(run.real.detections) + len(run.gen.detections)
    parts = [
        f"✅ {note}",
        f"{result.summary.n_samples} sample{'' if result.summary.n_samples == 1 else 's'} compared · "
        f"{cached} frames held in the detection cache "
        f"(threshold changes re-use them, no second forward pass).",
    ]
    for message in run.messages:
        parts.append(f"⚠ {message}")
    return "  \n".join(parts)


def _rescore_comparison(
    score_threshold: float,
    iou_threshold: float,
    normalized_distance: bool,
    single_target_mode: bool,
    sample_index: int,
    state_key: str | None,
) -> tuple:
    """Re-evaluate from the cache. No inference, so this is near-instant."""
    run: ComparisonRun | None = _fetch(state_key)
    if not isinstance(run, ComparisonRun):
        return (
            gr.update(), gr.update(), gr.update(), gr.update(), gr.update(),
        )
    eval_cfg = _rescore_config(run, score_threshold, iou_threshold, single_target_mode)
    result = evaluate_comparison(run, eval_cfg)
    preview, _ = build_comparison_preview(run, result, sample_index=int(sample_index or 0))
    return (
        summary_markdown(result.summary, distance_unit="px", single_target_mode=eval_cfg.single_target_mode),
        build_timeseries_figure(
            result.frames,
            score_threshold=eval_cfg.score_threshold,
            iou_threshold=eval_cfg.iou_match_threshold,
            normalized_distance=bool(normalized_distance),
            single_target_mode=eval_cfg.single_target_mode,
        ),
        build_status_figure(result.frames),
        preview,
        _frames_dataframe(result),
    )


def _render_sample(
    sample_index: int,
    score_threshold: float,
    iou_threshold: float,
    single_target_mode: bool,
    state_key: str | None,
):
    run: ComparisonRun | None = _fetch(state_key)
    if not isinstance(run, ComparisonRun):
        return None
    result = evaluate_comparison(
        run, _rescore_config(run, score_threshold, iou_threshold, single_target_mode)
    )
    preview, _ = build_comparison_preview(run, result, sample_index=int(sample_index or 0))
    return preview


def _export_comparison(
    score_threshold: float,
    iou_threshold: float,
    single_target_mode: bool,
    want_video: bool,
    state_key: str | None,
    progress: gr.Progress = gr.Progress(),
):
    run: ComparisonRun | None = _fetch(state_key)
    if not isinstance(run, ComparisonRun):
        return None, None, "⚠ Run an evaluation first."
    eval_cfg = _rescore_config(run, score_threshold, iou_threshold, single_target_mode)
    result = evaluate_comparison(run, eval_cfg)
    try:
        files, video, messages = export_comparison(
            run, result, write_video=bool(want_video), progress=progress
        )
    except Exception as exc:
        logger.exception("export failed")
        return None, None, f"⛔ **{type(exc).__name__}**: {exc}"
    lines = [f"✅ Wrote {len(files)} file(s) to `{files[0].parent}`."]
    lines += [f"ℹ {m}" for m in messages if m]
    return [str(p) for p in files], (str(video) if video else None), "  \n".join(lines)


# --------------------------------------------------------------------------
# Handlers -- single input
# --------------------------------------------------------------------------

def _run_single(
    file_value: Any,
    score_threshold: float,
    sample_fps: float,
    max_seconds: float,
    want_video: bool,
    progress: gr.Progress = gr.Progress(),
):
    path = _resolve_path(file_value)
    if not path:
        return "⚠ Upload an image or an MP4 first.", None, None, pd.DataFrame(), None
    eval_cfg = _eval_config(score_threshold, 0.3, sample_fps, max_seconds, 0.0)
    try:
        run = prepare_single(path, get_detector(), eval_cfg, progress=progress)
        result = evaluate_single(run, eval_cfg)
        files, video, preview, messages = export_single(
            run, result, write_video=bool(want_video), progress=progress
        )
    except Exception as exc:
        logger.exception("single-input analysis failed")
        return f"⛔ **{type(exc).__name__}**: {exc}", None, None, pd.DataFrame(), None

    text = _single_summary_markdown(run, result)
    if messages:
        text += "\n\n" + "\n".join(f"> ℹ {m}" for m in messages)
    return (
        text,
        preview,
        (str(video) if video else None),
        _detections_dataframe(result),
        [str(p) for p in files],
    )


# --------------------------------------------------------------------------
# Layout
# --------------------------------------------------------------------------

HEADER = """
# RT-DETRv2-L recognition agreement evaluator

Compares what **RT-DETRv2-L** detects in a **real camera** stream against what it
detects in a **NuRec-generated** stream, for the `person` class. Inference runs
locally; nothing is uploaded anywhere.
"""

PRIVACY_NOTE = """
**Data handling.** Uploads stay on this host. The Docker image bakes the pinned model
weights in and runs with `HF_HUB_OFFLINE=1`, so it makes no outbound request at all;
outside Docker the weights are fetched once and `HF_HUB_OFFLINE=1` forbids further access.
Gradio telemetry and public share tunnels are both disabled.
Uploaded files are deleted from the server cache after `RECOG_UPLOAD_TTL_SEC`
(default 24 h) and on shutdown; exports under `outputs/` are kept unless
`RECOG_OUTPUT_RETENTION_DAYS` is set.

**No ground truth.** "Detected in real only / generated only" are disagreements between
two detector outputs, not miss or false-positive rates. Video timing assumes constant
frame rate and pre-synchronised streams.
"""


def scheduled_stop_markdown(stop_at: str) -> str:
    """Banner for a host that powers itself off (scripts/ec2/autostop.sh)."""
    return (
        f"⏻ **This server powers off automatically at {stop_at}.** "
        "Download your exports before then; results that are only on screen are lost. "
        "The next user starts it again with `scripts/aws/recog-aws.sh connect`."
    )


def build_ui(
    detector: PersonDetector | None = None,
    *,
    delete_cache: tuple[int, int] | None = None,
) -> gr.Blocks:
    """Assemble the interface. The detector should already be loaded.

    ``delete_cache`` is passed straight to ``gr.Blocks`` (see
    :func:`app.housekeeping.upload_cache_policy`).
    """
    try:
        resolved = (detector or get_detector()).resolved_info()
        inference_cfg = (detector or get_detector()).cfg
    except Exception as exc:  # pragma: no cover - surfaced in the UI instead
        logger.error("detector unavailable: %r", exc)
        resolved, inference_cfg = {"error": repr(exc)}, InferenceConfig()

    manifest = build_manifest(inference_cfg, EvalConfig(), resolved=resolved)
    device_badge = f"`{resolved.get('device', '?')}`"
    ffmpeg_badge = "available" if has_ffmpeg() else "**missing** (MP4 falls back to mp4v)"

    with gr.Blocks(
        title="RT-DETRv2-L recognition evaluator",
        analytics_enabled=False,
        delete_cache=delete_cache,
    ) as demo:
        gr.Markdown(HEADER)
        gr.Markdown(
            elem_id="run-info",
            value=f"Model `{inference_cfg.model_id}` · device {device_badge} · "
            f"raw score floor `{inference_cfg.raw_score_floor}` (fixed) · "
            f"FFmpeg {ffmpeg_badge} · app v{__version__}"
        )
        stop_at = scheduled_stop()
        if stop_at:
            gr.Markdown(elem_id="scheduled-stop", value=scheduled_stop_markdown(stop_at))

        state_key = gr.State(value=None)

        with gr.Tabs():
            # ---------------------------------------------------- comparison
            with gr.Tab("Real vs generated", elem_id="tab-compare"):
                with gr.Row():
                    real_file = gr.File(elem_id="real-file",
                        label="Real camera (image or MP4)",
                        file_types=["image", "video"], type="filepath",
                    )
                    gen_file = gr.File(elem_id="gen-file",
                        label="NuRec generated (image or MP4)",
                        file_types=["image", "video"], type="filepath",
                    )

                with gr.Accordion("Sampling & time alignment (applied by the Run button)", open=True):
                    with gr.Row():
                        sample_fps = gr.Number(elem_id="sample-fps",
                            label="Evaluation rate (fps, 0 = min of both inputs)",
                            value=0, minimum=0, maximum=120, step=1,
                        )
                        max_seconds = gr.Number(elem_id="max-seconds",
                            label="Max seconds (0 = whole overlap)",
                            value=0, minimum=0, step=1,
                        )
                        offset_sec = gr.Number(elem_id="offset-sec",
                            label="Time offset applied to generated (s)",
                            value=0.0, step=0.1,
                        )
                run_btn = gr.Button("Run evaluation", elem_id="run-btn", variant="primary")

                with gr.Row():
                    score_slider = gr.Slider(elem_id="score-slider",
                        label="Confidence threshold (applies instantly — no re-inference)",
                        minimum=0.05, maximum=0.95, step=0.01, value=0.50,
                    )
                    iou_slider = gr.Slider(elem_id="iou-slider",
                        label="IoU match threshold (same person in both streams)",
                        minimum=0.05, maximum=0.95, step=0.05, value=0.30,
                    )
                with gr.Row():
                    single_target_mode = gr.Checkbox(elem_id="single-target-mode",
                        label="Single Target Mode — 1 detection per stream, IoU/centre/confidence "
                              "without the IoU gate (IoU 0 counts); multi-detection frames marked ambiguous",
                        value=True,
                    )
                    normalized_distance = gr.Checkbox(elem_id="normalized-distance",
                        label="Plot centre distance as a fraction of the frame diagonal "
                              "(unit only; different resolutions are never compared)",
                        value=False,
                    )

                status_md = gr.Markdown("Upload two inputs and press **Run evaluation**.", elem_id="status-md")

                with gr.Accordion("Time correspondence check", open=True):
                    alignment_md = gr.Markdown(elem_id="alignment-md")

                summary_md = gr.Markdown(elem_id="summary-md")
                status_plot = gr.Plot(elem_id="status-plot", label="Detection status timeline")
                timeseries_plot = gr.Plot(elem_id="timeseries-plot", label="Agreement over time")

                with gr.Accordion("Side-by-side frame viewer", open=True):
                    # Gradio requires minimum < maximum even while the slider is
                    # disabled; the run handler widens it to the real sample count.
                    sample_slider = gr.Slider(elem_id="sample-slider",
                        label="Sample index", minimum=0, maximum=1, step=1, value=0, interactive=False
                    )
                    comparison_image = gr.Image(elem_id="comparison-image",
                        label="Real (blue) vs generated (orange); thin box = the other stream's detection",
                        type="numpy", height=420,
                    )

                with gr.Accordion("Per-frame comparison table", open=False):
                    frames_table = gr.Dataframe(elem_id="frames-table",
                        label=f"First {MAX_TABLE_ROWS} samples", wrap=False, interactive=False
                    )

                with gr.Accordion("Export", open=True):
                    want_video = gr.Checkbox(elem_id="want-video",
                        label="Also render the annotated side-by-side MP4 (slower)", value=True
                    )
                    export_btn = gr.Button("Export CSV + MP4", elem_id="export-btn")
                    export_md = gr.Markdown(elem_id="export-md")
                    export_files = gr.File(elem_id="export-files", label="CSV / JSON exports", file_count="multiple")
                    export_video = gr.Video(elem_id="export-video", label="Annotated comparison MP4")

            # -------------------------------------------------- single input
            with gr.Tab("Single input", elem_id="tab-single"):
                gr.Markdown(
                    "Detect `person` in one image or MP4 — useful for checking a clip "
                    "before comparing it."
                )
                single_file = gr.File(elem_id="single-file",
                    label="Image or MP4", file_types=["image", "video"], type="filepath"
                )
                with gr.Row():
                    single_score = gr.Slider(elem_id="single-score",
                        label="Confidence threshold", minimum=0.05, maximum=0.95, step=0.01, value=0.50
                    )
                    single_fps = gr.Number(elem_id="single-fps",
                        label="Evaluation rate (fps, 0 = native)", value=0, minimum=0, maximum=120, step=1
                    )
                    single_max_seconds = gr.Number(elem_id="single-max-seconds",
                        label="Max seconds (0 = all)", value=0, minimum=0, step=1
                    )
                single_video_cb = gr.Checkbox(elem_id="single-video-cb", label="Render annotated MP4", value=True)
                single_btn = gr.Button("Run detection", elem_id="single-btn", variant="primary")
                single_md = gr.Markdown(elem_id="single-md")
                with gr.Row():
                    single_image = gr.Image(elem_id="single-image", label="Annotated frame", type="numpy", height=420)
                    single_video = gr.Video(elem_id="single-video", label="Annotated MP4")
                with gr.Accordion("Detections", open=False):
                    single_table = gr.Dataframe(elem_id="single-table", label="Per-detection rows", interactive=False)
                single_files = gr.File(elem_id="single-files", label="CSV / JSON exports", file_count="multiple")

            # ----------------------------------------------------- run info
            with gr.Tab("Model & run settings", elem_id="tab-settings"):
                gr.Markdown(manifest_markdown(manifest))
                gr.Markdown(PRIVACY_NOTE)
                with gr.Accordion("Full manifest (written beside every export)", open=False):
                    gr.JSON(value=manifest)

        # ------------------------------------------------------------ events
        run_inputs = [
            real_file, gen_file, score_slider, iou_slider,
            sample_fps, max_seconds, offset_sec, normalized_distance, single_target_mode, state_key,
        ]
        run_outputs = [
            status_md, alignment_md, summary_md, timeseries_plot, status_plot,
            comparison_image, frames_table, sample_slider, state_key,
        ]
        run_btn.click(_run_comparison, inputs=run_inputs, outputs=run_outputs)

        rescore_inputs = [
            score_slider, iou_slider, normalized_distance, single_target_mode, sample_slider, state_key,
        ]
        rescore_outputs = [summary_md, timeseries_plot, status_plot, comparison_image, frames_table]
        score_slider.release(_rescore_comparison, inputs=rescore_inputs, outputs=rescore_outputs)
        iou_slider.release(_rescore_comparison, inputs=rescore_inputs, outputs=rescore_outputs)
        normalized_distance.change(_rescore_comparison, inputs=rescore_inputs, outputs=rescore_outputs)
        single_target_mode.change(_rescore_comparison, inputs=rescore_inputs, outputs=rescore_outputs)

        sample_slider.release(
            _render_sample,
            inputs=[sample_slider, score_slider, iou_slider, single_target_mode, state_key],
            outputs=comparison_image,
        )

        export_btn.click(
            _export_comparison,
            inputs=[score_slider, iou_slider, single_target_mode, want_video, state_key],
            outputs=[export_files, export_video, export_md],
        )

        single_btn.click(
            _run_single,
            inputs=[single_file, single_score, single_fps, single_max_seconds, single_video_cb],
            outputs=[single_md, single_image, single_video, single_table, single_files],
        )

    return demo


#: Gradio 6 takes theme/css/js on ``launch()`` rather than ``Blocks()``.
#: The page is pinned to light mode so it matches the charts' light palette.
FORCE_LIGHT_JS = """
() => {
  document.body.classList.remove('dark');
  document.documentElement.classList.remove('dark');
}
"""

CSS = """
.gradio-container { max-width: 1400px !important; }
footer { display: none !important; }
"""


def launch_kwargs() -> dict[str, Any]:
    return {"js": FORCE_LIGHT_JS, "css": CSS}
