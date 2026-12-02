"""RT-DETRv2-L person detector (PyTorch / HF Transformers).

The model is loaded **once at process start** (see :func:`load_detector`) and
held as a module-level singleton, so no request pays the load cost and the UI
never swaps weights mid-session.

Inference always post-processes at the fixed :data:`app.config.RAW_SCORE_FLOOR`;
the user-facing confidence threshold is applied later as a pure filter
(:func:`app.metrics.filter_detections`). One forward pass therefore serves every
threshold the operator tries.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .config import InferenceConfig
from .metrics import Detection

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()
_DETECTOR: "PersonDetector | None" = None


def resolve_device(requested: str = "auto") -> str:
    """Map a requested device onto an actually available one."""
    import torch

    if requested == "auto":
        return "cuda" if torch.cuda.is_available() else "cpu"
    if requested.startswith("cuda") and not torch.cuda.is_available():
        raise RuntimeError(
            "device='cuda' was requested but torch.cuda.is_available() is False. "
            "Use --device cpu, or fix the CUDA/driver setup (see README)."
        )
    return requested


def _loaded_snapshot_commit(model_id: str, revision: str) -> str | None:
    """Commit SHA of the cached snapshot ``from_pretrained`` read from.

    The HF cache stores each download under ``snapshots/<commit-sha>/``, so the
    directory name is the authoritative commit of the files that were loaded.
    Returns None if it cannot be determined (e.g. a local directory model).
    """
    try:
        from huggingface_hub import try_to_load_from_cache

        path = try_to_load_from_cache(model_id, "config.json", revision=revision)
        if isinstance(path, str):
            parts = Path(path).parts
            if "snapshots" in parts:
                return parts[parts.index("snapshots") + 1]
    except Exception:  # pragma: no cover - environment dependent
        logger.debug("could not resolve the loaded snapshot commit", exc_info=True)
    return None


class PersonDetector:
    """Thin, deterministic wrapper around ``PekingU/rtdetr_v2_r50vd``."""

    def __init__(self, cfg: InferenceConfig | None = None) -> None:
        import torch
        from transformers import AutoImageProcessor, RTDetrV2ForObjectDetection

        self.cfg = cfg or InferenceConfig()
        self.device = resolve_device(self.cfg.device)
        self.torch_dtype = getattr(torch, self.cfg.dtype)

        if self.cfg.deterministic:
            # Fixed seed + no cuDNN autotuning => repeated runs on the same
            # input produce identical detections.
            torch.manual_seed(self.cfg.seed)
            if torch.cuda.is_available():
                torch.cuda.manual_seed_all(self.cfg.seed)
            torch.backends.cudnn.benchmark = False
            torch.backends.cudnn.deterministic = True

        logger.info("loading %s (revision=%s)", self.cfg.model_id, self.cfg.revision)
        self.processor = AutoImageProcessor.from_pretrained(
            self.cfg.model_id, revision=self.cfg.revision
        )
        self.model = RTDetrV2ForObjectDetection.from_pretrained(
            self.cfg.model_id, revision=self.cfg.revision, dtype=self.torch_dtype
        )
        self.model.to(self.device)
        self.model.eval()

        # Prove the weights on disk are the pinned commit, not whatever a
        # mutable ref happened to resolve to.
        self.loaded_commit_hash = _loaded_snapshot_commit(self.cfg.model_id, self.cfg.revision)
        if self.loaded_commit_hash and self.loaded_commit_hash != self.cfg.revision:
            raise RuntimeError(
                f"loaded model snapshot {self.loaded_commit_hash} != pinned revision "
                f"{self.cfg.revision}; refusing to run with unpinned weights"
            )

        self.id2label: dict[int, str] = {
            int(k): str(v) for k, v in self.model.config.id2label.items()
        }
        self.target_label_id = self._resolve_label_id(self.cfg.target_class)
        logger.info(
            "model ready on %s (%s); target class %r -> id %s",
            self.device,
            self.cfg.dtype,
            self.cfg.target_class,
            self.target_label_id,
        )

    def _resolve_label_id(self, name: str) -> int:
        """Look the target class up by name rather than trusting a magic index."""
        wanted = name.strip().lower()
        for idx, label in self.id2label.items():
            if str(label).strip().lower() == wanted:
                return idx
        raise ValueError(
            f"class {name!r} is not in this checkpoint's label map "
            f"({len(self.id2label)} classes)"
        )

    # ---------------------------------------------------------------- info
    def resolved_info(self) -> dict[str, Any]:
        """Facts only known after loading -- recorded in the run manifest."""
        import torch

        size = getattr(self.processor, "size", None)
        try:
            size_repr = dict(size) if size is not None else None
        except Exception:
            size_repr = {
                k: getattr(size, k, None) for k in ("height", "width", "shortest_edge", "longest_edge")
            }
        return {
            "device": self.device,
            "device_name": (
                torch.cuda.get_device_name(0) if self.device.startswith("cuda") else "cpu"
            ),
            "dtype": str(self.torch_dtype),
            "processor_class": type(self.processor).__name__,
            "processor_size": size_repr,
            "image_mean": list(getattr(self.processor, "image_mean", []) or []),
            "image_std": list(getattr(self.processor, "image_std", []) or []),
            "do_normalize": bool(getattr(self.processor, "do_normalize", False)),
            "do_resize": bool(getattr(self.processor, "do_resize", False)),
            "num_labels": len(self.id2label),
            "num_queries": int(getattr(self.model.config, "num_queries", -1)),
            "target_class": self.cfg.target_class,
            "target_label_id": self.target_label_id,
            "raw_score_floor": self.cfg.raw_score_floor,
            "model_revision_requested": self.cfg.revision,
            "model_revision_loaded": self.loaded_commit_hash,
            "cudnn_deterministic": bool(torch.backends.cudnn.deterministic),
            "cudnn_benchmark": bool(torch.backends.cudnn.benchmark),
        }

    # ----------------------------------------------------------- inference
    def detect_batch(self, images: Sequence[np.ndarray]) -> list[list[Detection]]:
        """Detect the target class in a batch of RGB uint8 ``HxWx3`` frames.

        Returns one list of :class:`~app.metrics.Detection` per input image,
        in original pixel coordinates, sorted by descending score, filtered
        down to the target class at the fixed raw score floor.
        """
        import torch

        if not images:
            return []

        target_sizes = [(int(img.shape[0]), int(img.shape[1])) for img in images]
        inputs = self.processor(images=list(images), return_tensors="pt")
        inputs = {k: v.to(self.device) for k, v in inputs.items()}

        with torch.inference_mode():
            outputs = self.model(**inputs)

        results = self.processor.post_process_object_detection(
            outputs,
            threshold=self.cfg.raw_score_floor,
            target_sizes=torch.tensor(target_sizes, device=self.device),
        )

        batch: list[list[Detection]] = []
        for res, (height, width) in zip(results, target_sizes):
            scores = res["scores"].detach().float().cpu().numpy()
            labels = res["labels"].detach().cpu().numpy().astype(int)
            boxes = res["boxes"].detach().float().cpu().numpy()
            dets: list[Detection] = []
            for score, label, box in zip(scores, labels, boxes):
                if int(label) != self.target_label_id:
                    continue
                x1, y1, x2, y2 = (float(v) for v in box)
                # Clip to the frame; RT-DETR can predict slightly outside it.
                x1 = min(max(x1, 0.0), float(width))
                x2 = min(max(x2, 0.0), float(width))
                y1 = min(max(y1, 0.0), float(height))
                y2 = min(max(y2, 0.0), float(height))
                if x2 <= x1 or y2 <= y1:
                    continue
                dets.append(
                    Detection(
                        box=(x1, y1, x2, y2),
                        score=float(score),
                        label=self.id2label[int(label)],
                    )
                )
            dets.sort(key=lambda d: (-d.score, d.box))
            batch.append(dets)
        return batch

    def detect(self, image: np.ndarray) -> list[Detection]:
        """Single-image convenience wrapper."""
        return self.detect_batch([image])[0]

    def warmup(self) -> float:
        """Pay for the first forward passes now, before the first request.

        Loading the weights does not initialise CUDA kernels, cuDNN or cuBLAS; the
        first inference does. Right after an EC2 stop/start (cold disk cache) that
        first request took 54 s on a g4dn.xlarge, against 0.06 s once warm. One
        single-frame pass (still images) and one full batch (videos) cover both UI
        paths. Returns the seconds spent; the results are discarded.
        """
        import time

        import torch

        started = time.perf_counter()
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        self.detect_batch([frame])
        if self.cfg.batch_size > 1:
            self.detect_batch([frame] * self.cfg.batch_size)
        if str(self.device).startswith("cuda"):
            torch.cuda.synchronize()
        return time.perf_counter() - started

    def detect_frames(
        self,
        frames: Sequence[np.ndarray],
        *,
        batch_size: int | None = None,
        progress: Any | None = None,
    ) -> list[list[Detection]]:
        """Batched inference over a frame sequence."""
        bs = batch_size or self.cfg.batch_size
        out: list[list[Detection]] = []
        total = len(frames)
        for start in range(0, total, bs):
            out.extend(self.detect_batch(frames[start : start + bs]))
            if progress is not None:
                try:
                    progress(min(start + bs, total) / max(1, total))
                except Exception:
                    pass
        return out


# --------------------------------------------------------------------- singleton

def load_detector(cfg: InferenceConfig | None = None, *, force: bool = False) -> PersonDetector:
    """Load (or return) the process-wide detector. Called once at startup."""
    global _DETECTOR
    with _LOCK:
        if _DETECTOR is None or force:
            _DETECTOR = PersonDetector(cfg)
        return _DETECTOR


def get_detector() -> PersonDetector:
    """Return the already-loaded detector; load on first use as a fallback."""
    if _DETECTOR is None:
        return load_detector()
    return _DETECTOR


def is_loaded() -> bool:
    return _DETECTOR is not None
