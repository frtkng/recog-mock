"""Export: per-frame CSV, summary CSV, run manifest JSON, and UI summaries.

Writing is done with the stdlib ``csv`` module so that ``None`` becomes an empty
cell (rather than the string "nan") and column order is exactly the declared
schema.
"""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from .alignment import TIMING_PRECONDITIONS, AlignmentPlan
from .evaluator import (
    FRAME_CSV_COLUMNS,
    FrameEvaluation,
    SequenceSummary,
    frames_to_rows,
)
from .metrics import Detection

import os

#: Where run directories go. Override with RECOG_OUTPUT_DIR (the container sets
#: /app/outputs, a bind-mounted host directory).
OUTPUT_ROOT = Path(
    os.environ.get("RECOG_OUTPUT_DIR") or Path(__file__).resolve().parent.parent / "outputs"
)


def slugify(text: str, *, max_length: int = 40) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text)).strip("-")
    return (cleaned or "run")[:max_length]


def make_run_dir(tag: str = "run", root: Path | None = None) -> Path:
    """A fresh timestamped directory for one run's artifacts."""
    base = root or OUTPUT_ROOT
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = base / f"{stamp}_{slugify(tag)}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _csv_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.6g}"
    return value


def write_frames_csv(frames: Sequence[FrameEvaluation], path: str | Path) -> Path:
    """Per-sample comparison table -- one row per evaluation timestamp."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(FRAME_CSV_COLUMNS))
        writer.writeheader()
        for row in frames_to_rows(frames):
            writer.writerow({k: _csv_value(v) for k, v in row.items()})
    return target


DETECTION_CSV_COLUMNS = (
    "sample_index", "timestamp_sec", "frame_index", "stream",
    "detection_index", "label", "confidence", "x1", "y1", "x2", "y2",
    "center_x", "center_y", "width", "height",
)


def write_detections_csv(
    rows: Sequence[tuple[int, float, int | None, str, Sequence[Detection]]],
    path: str | Path,
) -> Path:
    """Raw per-detection table. ``rows`` is (sample, t, frame_index, stream, dets)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(DETECTION_CSV_COLUMNS))
        writer.writeheader()
        for sample_index, timestamp, frame_index, stream, dets in rows:
            for det_index, det in enumerate(dets):
                cx, cy = det.center
                writer.writerow(
                    {
                        k: _csv_value(v)
                        for k, v in {
                            "sample_index": sample_index,
                            "timestamp_sec": round(timestamp, 6),
                            "frame_index": frame_index,
                            "stream": stream,
                            "detection_index": det_index,
                            "label": det.label,
                            "confidence": det.score,
                            "x1": det.box[0], "y1": det.box[1],
                            "x2": det.box[2], "y2": det.box[3],
                            "center_x": cx, "center_y": cy,
                            "width": det.width, "height": det.height,
                        }.items()
                    }
                )
    return target


def write_summary_csv(summary: SequenceSummary, path: str | Path) -> Path:
    """Long-format metric/value table -- easier to eyeball than 40 columns."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["metric", "value"])
        for key, value in summary.as_dict().items():
            writer.writerow([key, _csv_value(value)])
    return target


def write_manifest(manifest: dict[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False, default=str)
    return target


# --------------------------------------------------------------------------
# Human-readable summaries for the UI
# --------------------------------------------------------------------------

def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _num(value: float | None, digits: int = 3, suffix: str = "") -> str:
    return "n/a" if value is None else f"{value:.{digits}f}{suffix}"


def summary_markdown(
    summary: SequenceSummary,
    *,
    distance_unit: str = "px",
    single_target_mode: bool = True,
) -> str:
    """Headline agreement figures as Markdown.

    Wording rule: there is no ground truth, so nothing is called a miss or a
    false positive -- only "detected in real only" / "detected in generated only".
    """
    s = summary.as_dict()
    excluded = summary.n_excluded_neither + summary.n_excluded_out_of_range
    lines = [
        "### Agreement summary",
        "",
        f"**{summary.n_evaluable}** of **{summary.n_samples}** samples are evaluable "
        f"({excluded} excluded: {summary.n_excluded_neither} with no person in either stream, "
        f"{summary.n_excluded_out_of_range} with no counterpart frame).",
        "",
        "> No ground truth is used. *Real only* / *generated only* are disagreements between "
        "two detector outputs, **not** miss or false-positive rates.",
        "",
        "#### Detection presence",
        "",
        "| Metric | Value | Basis |",
        "| --- | --- | --- |",
        f"| Detection retention rate | **{_pct(summary.detection_retention_rate)}** | "
        f"both / (both + real only) = {summary.n_both}/{summary.n_both + summary.n_real_only} |",
        f"| Real-stream detection rate | {_pct(summary.real_detection_rate)} | "
        f"{summary.n_both + summary.n_real_only}/{summary.n_valid_samples} valid samples |",
        f"| Generated-stream detection rate | {_pct(summary.gen_detection_rate)} | "
        f"{summary.n_both + summary.n_gen_only}/{summary.n_valid_samples} valid samples |",
        f"| Evaluable rate | {_pct(summary.evaluable_rate)} | "
        f"{summary.n_evaluable}/{summary.n_samples} samples |",
        f"| Detection agreement | {_pct(summary.detection_agreement_rate)} | "
        f"{summary.n_both}/{summary.n_evaluable} evaluable samples |",
        f"| Detected in real only | {_pct(summary.real_only_rate)} | {summary.n_real_only}/{summary.n_evaluable} |",
        f"| Detected in generated only | {_pct(summary.gen_only_rate)} | {summary.n_gen_only}/{summary.n_evaluable} |",
        f"| Person-count agreement | {_pct(summary.count_agreement_rate)} | {summary.n_evaluable} evaluable samples |",
        "",
    ]

    if not summary.geometry_comparable:
        geometry_note = [
            "> ⛔ **Geometric metrics are disabled**: the two inputs differ in resolution, so IoU, "
            "centre offsets and box matching are not computed. Presence and confidence above "
            "are still valid.",
            "",
        ]
    else:
        geometry_note = []

    single_block = [
        "#### Single Target Mode (exactly one detection per stream, no IoU gate)",
        "",
        "| Metric | Value | Basis |",
        "| --- | --- | --- |",
        f"| Single-target samples | {summary.n_single_target} | "
        f"{_pct(summary.single_target_rate_within_both)} of {summary.n_both} both-detected |",
        f"| Ambiguous (multiple detections) | {summary.n_ambiguous} | held out of single-target figures |",
        f"| Mean IoU | **{_num(s.get('single_iou_mean'))}** | {s.get('single_iou_n', 0)} samples, IoU 0 included |",
        f"| Samples with IoU = 0 | {summary.n_single_target_iou_zero} | non-overlapping boxes |",
        f"| IoU 5th percentile | {_num(s.get('single_iou_p05'))} | |",
        f"| Mean centre distance | {_num(s.get('single_center_distance_mean'), 2, f' {distance_unit}')} | |",
        f"| 95th pct centre distance | {_num(s.get('single_center_distance_p95'), 2, f' {distance_unit}')} | |",
        f"| Mean confidence difference | {_num(s.get('single_conf_diff_mean'))} | signed, generated − real |",
        f"| Mean absolute conf. difference | {_num(s.get('single_conf_abs_diff_mean'))} | |",
        "",
    ]
    matching_block = [
        "#### IoU matching (all detections, one-to-one, IoU ≥ match threshold)",
        "",
        "| Metric | Value | Basis |",
        "| --- | --- | --- |",
        f"| Localised when both detected | {_pct(summary.match_rate_within_both)} | {summary.n_both} both-detected samples |",
        f"| Mean IoU | **{_num(s.get('iou_mean'))}** | {s.get('iou_n', 0)} matched pairs |",
        f"| Median IoU | {_num(s.get('iou_median'))} | |",
        f"| IoU 5th percentile | {_num(s.get('iou_p05'))} | worst-case localisation |",
        f"| Mean centre distance | {_num(s.get('center_distance_mean'), 2, f' {distance_unit}')} | |",
        f"| 95th pct centre distance | {_num(s.get('center_distance_p95'), 2, f' {distance_unit}')} | |",
        f"| Mean centre distance (norm.) | {_num(s.get('center_distance_norm_mean'), 4)} | fraction of frame diagonal (same resolution only) |",
        f"| Mean confidence difference | {_num(s.get('conf_diff_mean'))} | signed, generated − real |",
        f"| Mean absolute conf. difference | {_num(s.get('conf_abs_diff_mean'))} | |",
        f"| Mean confidence (real) | {_num(s.get('conf_real_matched_mean'))} | matched pairs |",
        f"| Mean confidence (generated) | {_num(s.get('conf_gen_matched_mean'))} | matched pairs |",
        "",
    ]
    lines += geometry_note
    lines += (single_block + matching_block) if single_target_mode else (matching_block + single_block)

    if summary.n_detected_but_unmatched:
        lines += [
            f"> ⚠ **{summary.n_detected_but_unmatched}** sample(s) had a person in both streams but no "
            f"box pair cleared the IoU match threshold — the streams agree someone is present "
            f"and disagree about where.",
            "",
        ]
    if summary.n_evaluable == 0:
        lines += ["> ⚠ Nothing was evaluable. Check the confidence threshold and the time alignment."]
    return "\n".join(lines).rstrip()


def alignment_markdown(plan: AlignmentPlan) -> str:
    """The time-correspondence check, rendered for the UI."""
    real, gen = plan.real, plan.gen
    lines = [
        "### Time correspondence check",
        "",
        "| | Real camera | NuRec generated |",
        "| --- | --- | --- |",
        f"| Resolution | {real.width}×{real.height} | {gen.width}×{gen.height} |",
        f"| Frame rate | {real.fps:.3f} fps | {gen.fps:.3f} fps |",
        f"| Frames | {real.frame_count} | {gen.frame_count} |",
        f"| Duration | {real.duration_sec:.3f} s | {gen.duration_sec:.3f} s |",
        "",
        f"Evaluated on a common timebase of **{plan.sample_fps:.3f} fps**, "
        f"**{plan.n_samples}** sample{'' if plan.n_samples == 1 else 's'} "
        f"over t = [{plan.window_start_sec:.3f}, {plan.window_end_sec:.3f}] s "
        f"of the real stream's timeline (offset applied to generated: {plan.offset_sec:+.3f} s).",
        "",
    ]
    warnings = [f for f in plan.findings if f.level in ("warning", "error")]
    infos = [f for f in plan.findings if f.level == "info"]
    if warnings:
        lines.append("**Findings requiring attention**")
        lines.append("")
        for finding in warnings:
            icon = "⚠" if finding.level == "warning" else "⛔"
            lines.append(f"- {icon} {finding.message}")
        lines.append("")
    else:
        lines += ["✅ No frame-rate, duration or resolution mismatch beyond tolerance.", ""]
    if real.fps > 0 or gen.fps > 0:
        lines.append("**Preconditions (assumed, not verified)**")
        lines.append("")
        lines += [f"- {text}" for text in TIMING_PRECONDITIONS]
        lines.append("")
    if infos:
        lines.append("<details><summary>Notes</summary>")
        lines.append("")
        for finding in infos:
            lines.append(f"- {finding.message}")
        lines.append("")
        lines.append("</details>")
    return "\n".join(lines)


def manifest_markdown(manifest: dict[str, Any]) -> str:
    """Fixed model/inference settings, rendered for the UI."""
    inference = manifest.get("inference_config", {})
    resolved = manifest.get("resolved", {})
    runtime = manifest.get("runtime", {})
    torch_info = runtime.get("torch", {})
    packages = runtime.get("packages", {})
    rows = [
        ("Model", f"`{inference.get('model_id')}` ({inference.get('model_variant')})"),
        ("Hub revision (pinned SHA)", f"`{inference.get('revision')}` (loaded: `{resolved.get('model_revision_loaded')}`)"),
        ("Target class", f"`{resolved.get('target_class')}` → label id {resolved.get('target_label_id')}"),
        ("Raw score floor (fixed)", str(inference.get("raw_score_floor"))),
        ("Device", f"{resolved.get('device')} — {resolved.get('device_name')}"),
        ("Precision", str(resolved.get("dtype"))),
        ("Input size", str(resolved.get("processor_size"))),
        ("Pre-processing", f"resize={resolved.get('do_resize')}, normalize={resolved.get('do_normalize')}"),
        ("Decoder queries", str(resolved.get("num_queries"))),
        ("Determinism", f"seed={inference.get('seed')}, cudnn.deterministic={resolved.get('cudnn_deterministic')}, cudnn.benchmark={resolved.get('cudnn_benchmark')}"),
        ("torch", f"{torch_info.get('version')} (CUDA {torch_info.get('cuda_version')})"),
        ("transformers", str(packages.get("transformers"))),
        ("App version", f"{runtime.get('app_version')} (git `{runtime.get('git_commit')}`, source: {(runtime.get('git') or {}).get('source')})"),
        ("Offline mode", f"HF_HUB_OFFLINE={(runtime.get('offline') or {}).get('HF_HUB_OFFLINE')}"),
    ]
    lines = ["### Fixed model & inference settings", "", "| Setting | Value |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in rows]
    lines += [
        "",
        "These are recorded verbatim in `manifest.json` next to every export, so a result "
        "can always be traced back to the exact configuration that produced it.",
    ]
    return "\n".join(lines)
