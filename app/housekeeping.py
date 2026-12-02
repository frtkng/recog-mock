"""Filesystem housekeeping: output-directory checks, retention, temp cleanup.

Pure stdlib, so the policy is unit-tested without Gradio or OpenCV.

Data-handling policy (also in README §10):

* **Uploads** live in Gradio's cache (``GRADIO_TEMP_DIR``). Gradio deletes any
  cached upload older than ``RECOG_UPLOAD_TTL_SEC`` (default 24 h), checked
  every ``RECOG_UPLOAD_SWEEP_SEC`` (default 1 h), and clears the cache when the
  server shuts down.
* **Intermediate video files** (the mp4v pass before H.264 re-encoding) are
  written to a private temp directory that is removed as soon as the final MP4
  exists, success or failure.
* **Outputs** (``RECOG_OUTPUT_DIR``) are deliverables and are kept by default.
  Set ``RECOG_OUTPUT_RETENTION_DAYS`` > 0 to delete run directories older than
  that at startup. Only directories named like a run (``YYYYMMDD-HHMMSS_*``)
  are ever touched.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

logger = logging.getLogger(__name__)

RUN_DIR_RE = re.compile(r"^\d{8}-\d{6}_")

DEFAULT_UPLOAD_TTL_SEC = 24 * 3600
DEFAULT_UPLOAD_SWEEP_SEC = 3600


class OutputDirError(RuntimeError):
    """The output directory is missing or not writable by this process."""


def check_writable(directory: str | Path) -> Path:
    """Create ``directory`` if needed and prove this process can write into it.

    Raises :class:`OutputDirError` with an actionable message otherwise -- far
    better at startup than as a failed export after a long inference run.
    """
    path = Path(directory)
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path, prefix=".write-test-", delete=True):
            pass
    except OSError as exc:
        uid = os.getuid() if hasattr(os, "getuid") else "?"
        gid = os.getgid() if hasattr(os, "getgid") else "?"
        raise OutputDirError(
            f"output directory {path} is not writable by uid={uid} gid={gid} ({exc.strerror}). "
            f"On the host, give the bind-mounted directory to that uid "
            f"(e.g. `sudo chown -R {uid}:{gid} outputs`) or rebuild the image with "
            f"--build-arg APP_UID=$(id -u) --build-arg APP_GID=$(id -g)."
        ) from exc
    return path


def purge_old_runs(
    root: str | Path,
    max_age_days: float,
    *,
    now: float | None = None,
) -> list[Path]:
    """Delete run directories under ``root`` older than ``max_age_days``.

    ``max_age_days <= 0`` disables purging. Only immediate children whose name
    matches a run directory are considered; anything else (``.gitkeep``, a
    user's own folder) is left alone. Returns the deleted paths.
    """
    if max_age_days <= 0:
        return []
    base = Path(root)
    if not base.is_dir():
        return []
    cutoff = (now if now is not None else time.time()) - max_age_days * 86400.0
    removed: list[Path] = []
    for child in sorted(base.iterdir()):
        if not child.is_dir() or child.is_symlink() or not RUN_DIR_RE.match(child.name):
            continue
        try:
            if child.stat().st_mtime < cutoff:
                shutil.rmtree(child)
                removed.append(child)
        except OSError as exc:  # pragma: no cover - environment dependent
            logger.warning("could not purge %s: %s", child, exc)
    if removed:
        logger.info("purged %d run director%s older than %g day(s) from %s",
                    len(removed), "y" if len(removed) == 1 else "ies", max_age_days, base)
    return removed


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        logger.warning("ignoring non-numeric %s=%r", name, raw)
        return default


def output_retention_days() -> float:
    return _env_float("RECOG_OUTPUT_RETENTION_DAYS", 0.0)


#: What scripts/ec2/autostop.sh writes, e.g. "2026-12-03 22:00 JST" (zone may be "+09").
_STOP_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2} [A-Za-z0-9+:-]{1,8}$")


def scheduled_stop() -> str | None:
    """The host's scheduled power-off time (``RECOG_SCHEDULED_STOP``), if any.

    On the AWS host, scripts/ec2/app.sh passes the time that autostop.sh scheduled
    for this boot. Anything not shaped like that is ignored (and logged), so the
    value can never inject markup into the page.
    """
    raw = os.environ.get("RECOG_SCHEDULED_STOP", "").strip()
    if not raw:
        return None
    if not _STOP_AT_RE.match(raw):
        logger.warning("ignoring malformed RECOG_SCHEDULED_STOP=%r", raw[:60])
        return None
    return raw


def upload_cache_policy() -> tuple[int, int] | None:
    """``(sweep_every_sec, max_age_sec)`` for ``gr.Blocks(delete_cache=...)``.

    ``RECOG_UPLOAD_TTL_SEC=0`` disables time-based deletion (not recommended).
    """
    ttl = int(_env_float("RECOG_UPLOAD_TTL_SEC", DEFAULT_UPLOAD_TTL_SEC))
    if ttl <= 0:
        return None
    sweep = int(_env_float("RECOG_UPLOAD_SWEEP_SEC", DEFAULT_UPLOAD_SWEEP_SEC))
    return (max(60, min(sweep, ttl)), ttl)
