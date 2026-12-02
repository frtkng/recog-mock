"""Output-dir checks, retention, temp cleanup, smoke-sample prep (review item #8/#9)."""

import hashlib
import os
import time
from pathlib import Path

import numpy as np
import pytest

from app import housekeeping
from app.housekeeping import (
    OutputDirError,
    check_writable,
    purge_old_runs,
    upload_cache_policy,
)


# ------------------------------------------------------------ writability

def test_check_writable_creates_the_directory(tmp_path):
    target = tmp_path / "a" / "outputs"
    assert check_writable(target) == target
    assert target.is_dir()
    assert list(target.iterdir()) == []  # the probe file is gone


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores permissions")
def test_check_writable_explains_a_read_only_directory(tmp_path):
    target = tmp_path / "ro"
    target.mkdir()
    target.chmod(0o500)
    try:
        with pytest.raises(OutputDirError, match="not writable by uid="):
            check_writable(target)
    finally:
        target.chmod(0o700)


# --------------------------------------------------------------- retention

def _age(path: Path, days: float) -> None:
    t = time.time() - days * 86400
    os.utime(path, (t, t))


def test_purge_removes_only_old_run_directories(tmp_path):
    old_run = tmp_path / "20240101-000000_compare_a_vs_b"
    new_run = tmp_path / "20261201-000000_compare_a_vs_b"
    foreign = tmp_path / "keep-me"
    gitkeep = tmp_path / ".gitkeep"
    for d in (old_run, new_run, foreign):
        d.mkdir()
    gitkeep.write_text("")
    _age(old_run, 30)
    _age(foreign, 30)
    _age(new_run, 1)

    removed = purge_old_runs(tmp_path, 7)
    assert removed == [old_run]
    assert not old_run.exists()
    assert new_run.exists() and foreign.exists() and gitkeep.exists()


@pytest.mark.parametrize("days", [0, -1])
def test_purge_is_disabled_by_default(tmp_path, days):
    run = tmp_path / "20000101-000000_x"
    run.mkdir()
    _age(run, 9999)
    assert purge_old_runs(tmp_path, days) == []
    assert run.exists()


def test_purge_tolerates_a_missing_root(tmp_path):
    assert purge_old_runs(tmp_path / "nope", 1) == []


# ----------------------------------------------------------- upload cache

def test_upload_cache_policy_defaults_to_24h(monkeypatch):
    monkeypatch.delenv("RECOG_UPLOAD_TTL_SEC", raising=False)
    monkeypatch.delenv("RECOG_UPLOAD_SWEEP_SEC", raising=False)
    assert upload_cache_policy() == (3600, 86400)


def test_upload_cache_policy_from_env(monkeypatch):
    monkeypatch.setenv("RECOG_UPLOAD_TTL_SEC", "600")
    monkeypatch.setenv("RECOG_UPLOAD_SWEEP_SEC", "5")
    assert upload_cache_policy() == (60, 600)  # sweep clamped to >= 60 s


def test_upload_cache_policy_can_be_disabled(monkeypatch):
    monkeypatch.setenv("RECOG_UPLOAD_TTL_SEC", "0")
    assert upload_cache_policy() is None


def test_retention_env_parsing(monkeypatch):
    monkeypatch.setenv("RECOG_OUTPUT_RETENTION_DAYS", "14")
    assert housekeeping.output_retention_days() == 14.0
    monkeypatch.setenv("RECOG_OUTPUT_RETENTION_DAYS", "abc")
    assert housekeeping.output_retention_days() == 0.0


# ---------------------------------------------------- video temp cleanup

def test_video_writer_removes_its_temp_directory(tmp_path):
    from app.media import AnnotatedVideoWriter

    writer = AnnotatedVideoWriter(tmp_path / "out.mp4", fps=5)
    tmpdir = writer._tmpdir
    for _ in range(3):
        writer.write(np.zeros((32, 32, 3), np.uint8))
    out = writer.close()
    assert out is not None and out.exists()
    assert not tmpdir.exists()


def test_video_writer_cleans_up_when_nothing_was_written(tmp_path):
    from app.media import AnnotatedVideoWriter

    writer = AnnotatedVideoWriter(tmp_path / "out.mp4", fps=5)
    assert writer.close() is None
    assert not writer._tmpdir.exists()


def test_video_writer_cleans_up_on_error(tmp_path):
    from app.media import AnnotatedVideoWriter

    with pytest.raises(RuntimeError):
        with AnnotatedVideoWriter(tmp_path / "out.mp4", fps=5) as writer:
            writer.write(np.zeros((32, 32, 3), np.uint8))
            tmpdir = writer._tmpdir
            raise RuntimeError("boom")
    assert not tmpdir.exists()


# ----------------------------------------------------- smoke-sample prep

def _load_prepare():
    import importlib.util

    path = Path(__file__).resolve().parent.parent / "scripts" / "prepare_smoke_samples.py"
    spec = importlib.util.spec_from_file_location("prepare_smoke_samples", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pinned_image_is_verified_by_sha256(tmp_path):
    prep = _load_prepare()
    src = tmp_path / "src.jpg"
    src.write_bytes(b"pretend jpeg")
    good = hashlib.sha256(b"pretend jpeg").hexdigest()

    dest = prep.fetch_pinned_image(tmp_path / "out" / "x.jpg", url=src.as_uri(), expected_sha256=good)
    assert dest.read_bytes() == b"pretend jpeg"

    with pytest.raises(SystemExit, match="SHA-256 mismatch"):
        prep.fetch_pinned_image(tmp_path / "out2" / "x.jpg", url=src.as_uri(), expected_sha256="0" * 64)
    assert not (tmp_path / "out2" / "x.jpg").exists()
    assert not (tmp_path / "out2" / "x.jpg.part").exists()


def test_pinned_constants_look_right():
    prep = _load_prepare()
    assert len(prep.PINNED_IMAGE_SHA256) == 64
    assert prep.PINNED_IMAGE_URL.endswith(".jpg")


def test_check_mode_reports_missing_samples(tmp_path, capsys):
    prep = _load_prepare()
    assert prep.main(["--check", "--outdir", str(tmp_path)]) == 1
    (tmp_path / "real.mp4").write_bytes(b"x")
    (tmp_path / "generated.mp4").write_bytes(b"x")
    assert prep.main(["--check", "--outdir", str(tmp_path)]) == 0


# ------------------------------------------------------ scheduled power-off

@pytest.mark.parametrize("value", ["2026-12-03 22:00 JST", "2026-12-04 01:30 +09", "2026-12-03 13:00 UTC"])
def test_scheduled_stop_accepts_what_autostop_writes(monkeypatch, value):
    monkeypatch.setenv("RECOG_SCHEDULED_STOP", value + "\n")
    assert housekeeping.scheduled_stop() == value


@pytest.mark.parametrize("value", ["", "   ", "tonight", "2026-12-03 22:00 JST <script>", "**bold** 22:00"])
def test_scheduled_stop_ignores_anything_else(monkeypatch, value):
    monkeypatch.setenv("RECOG_SCHEDULED_STOP", value)
    assert housekeeping.scheduled_stop() is None


def test_scheduled_stop_absent(monkeypatch):
    monkeypatch.delenv("RECOG_SCHEDULED_STOP", raising=False)
    assert housekeeping.scheduled_stop() is None
