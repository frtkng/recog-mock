"""Frozen model/inference configuration and run provenance ("manifest").

Pure module: importable without torch, transformers, gradio or OpenCV so that
the comparison logic can be unit-tested on any machine.

Design note -- two thresholds, deliberately:

* ``RAW_SCORE_FLOOR`` is part of the *fixed* inference configuration. Every
  forward pass post-processes at this floor and the detections are cached.
* ``EvalConfig.score_threshold`` is the *user-facing* confidence threshold. It
  is a pure filter over the cached detections, so moving the slider never
  re-runs the model and can never change the numbers in a non-reproducible way.
"""

from __future__ import annotations

import hashlib
import os
import platform
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APP_NAME = "recog-mock"
APP_VERSION = "0.1.0"

# --------------------------------------------------------------------------
# Frozen model identity
# --------------------------------------------------------------------------
# RT-DETRv2-L is the ResNet-50-vd variant of RT-DETRv2 (r18vd=S, r34vd=M,
# r50vd=L, r101vd=X in the upstream naming).
MODEL_ID = "PekingU/rtdetr_v2_r50vd"
MODEL_VARIANT = "RT-DETRv2-L"

# Pin the Hub revision so the weights cannot silently change between runs.
# "main" is the default; set RECOG_MODEL_REVISION to a commit SHA to hard-pin.
MODEL_REVISION = os.environ.get("RECOG_MODEL_REVISION", "main")

# The only class under evaluation for this MVP.
TARGET_CLASS = "person"

# Fixed post-processing floor (see module docstring).
RAW_SCORE_FLOOR = 0.05

# Inference is run in fp32 with cuDNN autotuning disabled: a fixed input gives
# a bit-identical output, which is what "model and inference settings are
# fixed and recorded" requires.
DEFAULT_DTYPE = "float32"


@dataclass(frozen=True)
class InferenceConfig:
    """Everything that can change a raw model output. Recorded in the manifest."""

    model_id: str = MODEL_ID
    model_variant: str = MODEL_VARIANT
    revision: str = MODEL_REVISION
    device: str = "auto"  # "auto" | "cuda" | "cuda:N" | "cpu"
    dtype: str = DEFAULT_DTYPE
    raw_score_floor: float = RAW_SCORE_FLOOR
    target_class: str = TARGET_CLASS
    batch_size: int = 8
    seed: int = 0
    deterministic: bool = True

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EvalConfig:
    """Everything that can change an evaluation result. Recorded in the manifest."""

    # User-facing confidence threshold (pure filter over cached detections).
    score_threshold: float = 0.50
    # Minimum IoU for a real/generated box to be considered the same person.
    iou_match_threshold: float = 0.30
    # Common evaluation timebase. None -> min(fps_real, fps_gen).
    sample_fps: float | None = None
    # 0 -> evaluate the whole (overlapping) duration.
    max_seconds: float = 0.0
    # Constant time shift applied to the *generated* video, in seconds.
    # Positive means the generated video lags the real one.
    offset_sec: float = 0.0
    # Time-correspondence check tolerances.
    fps_tolerance: float = 0.01
    duration_tolerance_sec: float = 0.20

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------------
# Provenance
# --------------------------------------------------------------------------

def sha256_file(path: str | Path, chunk_size: int = 1 << 20) -> str:
    """Stable content hash of an input file, for run provenance."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pkg_version(name: str) -> str | None:
    try:
        from importlib.metadata import version

        return version(name)
    except Exception:
        return None


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=Path(__file__).resolve().parent.parent,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return out.stdout.strip() or None
    except Exception:
        return None


def runtime_info() -> dict[str, Any]:
    """Versions / hardware actually in use. Imports torch lazily on purpose."""
    info: dict[str, Any] = {
        "app": APP_NAME,
        "app_version": APP_VERSION,
        "git_commit": _git_commit(),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "packages": {
            name: _pkg_version(name)
            for name in ("torch", "transformers", "gradio", "opencv-python-headless", "plotly", "numpy")
        },
        "torch": {"available": False},
    }
    try:
        import torch

        info["torch"] = {
            "available": True,
            "version": torch.__version__,
            "cuda_available": torch.cuda.is_available(),
            "cuda_version": torch.version.cuda,
            "device_count": torch.cuda.device_count() if torch.cuda.is_available() else 0,
            "device_names": [
                torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())
            ]
            if torch.cuda.is_available()
            else [],
        }
    except Exception as exc:  # pragma: no cover - environment dependent
        info["torch"] = {"available": False, "error": repr(exc)}
    return info


def build_manifest(
    inference_cfg: InferenceConfig,
    eval_cfg: EvalConfig,
    *,
    inputs: dict[str, Any] | None = None,
    resolved: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The record written next to every export, and shown in the UI.

    ``resolved`` carries values only known after the model is loaded (effective
    device, resolved person label id, image-processor size, ...).
    """
    manifest: dict[str, Any] = {
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inference_config": inference_cfg.as_dict(),
        "eval_config": eval_cfg.as_dict(),
        "resolved": resolved or {},
        "inputs": inputs or {},
        "runtime": runtime_info(),
    }
    if extra:
        manifest.update(extra)
    return manifest
