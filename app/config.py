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
import re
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

# The Hub revision is pinned to a full 40-hex **commit SHA**, never a branch or
# tag: "main" can move, a commit cannot. The Dockerfile's MODEL_REVISION build
# arg must equal this value (tests/test_deploy_config.py enforces it), so the
# weights baked into the image are exactly the ones the code asks for.
#
# Upgrading the weights is a deliberate code change: update this constant and
# the Dockerfile ARG together, rebuild, and re-run the smoke test.
PINNED_MODEL_REVISION = "282494075698cab9faa1096ae26856890030c817"

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def is_commit_sha(value: str | None) -> bool:
    """True for a full, lower-case 40-hex git commit SHA."""
    return bool(value) and bool(_SHA_RE.fullmatch(str(value)))


def _resolve_model_revision() -> str:
    """Pinned SHA, optionally overridden by RECOG_MODEL_REVISION (must also be a SHA)."""
    value = os.environ.get("RECOG_MODEL_REVISION", "").strip() or PINNED_MODEL_REVISION
    if not is_commit_sha(value):
        raise ValueError(
            f"RECOG_MODEL_REVISION={value!r} is not a 40-hex commit SHA. Branch or tag "
            f"names (e.g. 'main') are refused because they can move between runs."
        )
    return value


MODEL_REVISION = _resolve_model_revision()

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

    def __post_init__(self) -> None:
        if not is_commit_sha(self.revision):
            raise ValueError(
                f"InferenceConfig.revision={self.revision!r} must be a 40-hex commit SHA"
            )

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
    # Single Target Mode: headline IoU / centre / confidence figures come from
    # frames with exactly one detection per stream, with no IoU gate (IoU 0
    # counts). Both modes are always computed and exported; this only picks
    # which one the summary, plot and video caption lead with.
    single_target_mode: bool = True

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


#: Values the Docker build may leave in RECOG_GIT_COMMIT when it was not told.
_UNKNOWN_COMMITS = {"", "unknown", "none", "null"}


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args],
            cwd=Path(__file__).resolve().parent.parent,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return out.stdout.strip() if out.returncode == 0 else None
    except Exception:
        return None


def app_git_info() -> dict[str, Any]:
    """The application's git commit, and where that fact came from.

    Inside the Docker image there is no ``.git`` (it is in .dockerignore), so
    the build bakes the full SHA into ``RECOG_GIT_COMMIT``; that wins. Outside
    a container the working tree is asked directly, including whether it has
    uncommitted changes (a dirty tree means the SHA alone does not reproduce
    the run).
    """
    env = os.environ.get("RECOG_GIT_COMMIT", "").strip()
    if env.lower() not in _UNKNOWN_COMMITS:
        return {
            "commit": env,
            "source": "image" if os.environ.get("RECOG_IN_CONTAINER") == "1" else "env",
            "is_full_sha": is_commit_sha(env),
            "dirty": None,  # unknown: the build context is not a git tree
        }
    sha = _git("rev-parse", "HEAD")
    if sha:
        status = _git("status", "--porcelain", "--untracked-files=no")
        return {
            "commit": sha,
            "source": "git",
            "is_full_sha": is_commit_sha(sha),
            "dirty": bool(status) if status is not None else None,
        }
    return {"commit": None, "source": None, "is_full_sha": False, "dirty": None}


def _git_commit() -> str | None:
    return app_git_info()["commit"]


#: Environment switches that decide whether anything can leave the host.
OFFLINE_ENV_VARS = (
    "HF_HUB_OFFLINE",
    "TRANSFORMERS_OFFLINE",
    "HF_HUB_DISABLE_TELEMETRY",
    "GRADIO_ANALYTICS_ENABLED",
)


def offline_settings() -> dict[str, Any]:
    """Snapshot of the network-related environment, for the manifest."""
    values = {name: os.environ.get(name) for name in OFFLINE_ENV_VARS}
    values["offline"] = os.environ.get("HF_HUB_OFFLINE", "").strip().lower() in {"1", "true", "yes", "on"}
    return values


def runtime_info() -> dict[str, Any]:
    """Versions / hardware actually in use. Imports torch lazily on purpose."""
    git = app_git_info()
    info: dict[str, Any] = {
        "app": APP_NAME,
        "app_version": APP_VERSION,
        "git_commit": git["commit"],
        "git": git,
        "offline": offline_settings(),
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
        # Top-level so it is the first thing a reviewer sees.
        "app_git_commit": app_git_info()["commit"],
        "model_revision": inference_cfg.revision,
        "inference_config": inference_cfg.as_dict(),
        "eval_config": eval_cfg.as_dict(),
        "resolved": resolved or {},
        "inputs": inputs or {},
        "runtime": runtime_info(),
    }
    if extra:
        manifest.update(extra)
    return manifest
