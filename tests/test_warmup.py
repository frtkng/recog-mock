"""Start-up warm-up inference (first request after a cold boot took 54 s on AWS)."""

import pytest

from app.config import InferenceConfig
from app.detector import PersonDetector


def _bare_detector(batch_size: int) -> tuple[PersonDetector, list[int]]:
    det = object.__new__(PersonDetector)  # no model: detect_batch is replaced below
    det.cfg = InferenceConfig(device="cpu", batch_size=batch_size)
    det.device = "cpu"
    calls: list[int] = []

    def fake_detect_batch(images):
        assert all(img.shape == (480, 640, 3) and img.dtype.name == "uint8" for img in images)
        calls.append(len(images))
        return [[] for _ in images]

    det.detect_batch = fake_detect_batch
    return det, calls


def test_warmup_covers_the_still_image_and_the_video_batch_paths():
    det, calls = _bare_detector(batch_size=8)
    seconds = det.warmup()
    assert calls == [1, 8]
    assert seconds >= 0.0


def test_warmup_with_batch_size_one_runs_once():
    det, calls = _bare_detector(batch_size=1)
    det.warmup()
    assert calls == [1]


class _FakeDetector:
    def __init__(self, order):
        self.order = order

    def resolved_info(self):
        return {"device": "cpu", "device_name": "cpu", "target_class": "person", "target_label_id": 0}

    def warmup(self):
        self.order.append("warmup")
        return 0.01


class _Stop(Exception):
    pass


def _run_main_until_ui(monkeypatch, tmp_path, env_value):
    import main
    from app import ui

    order: list[str] = []
    # The Docker image sets RECOG_REQUIRE_GPU=1, which would stop main() before the warm-up.
    monkeypatch.delenv("RECOG_REQUIRE_GPU", raising=False)
    monkeypatch.setattr(main, "OUTPUT_ROOT", tmp_path)
    monkeypatch.setattr(main, "load_detector", lambda cfg: _FakeDetector(order))

    def stop_at_ui(*args, **kwargs):
        order.append("build_ui")
        raise _Stop

    monkeypatch.setattr(ui, "build_ui", stop_at_ui)
    if env_value is None:
        monkeypatch.delenv("RECOG_WARMUP", raising=False)
    else:
        monkeypatch.setenv("RECOG_WARMUP", env_value)
    with pytest.raises(_Stop):
        main.main(["--device", "cpu"])
    return order


def test_main_warms_up_before_the_server_starts(monkeypatch, tmp_path):
    assert _run_main_until_ui(monkeypatch, tmp_path, None) == ["warmup", "build_ui"]


def test_warmup_can_be_switched_off(monkeypatch, tmp_path):
    assert _run_main_until_ui(monkeypatch, tmp_path, "0") == ["build_ui"]


def test_health_and_start_waits_cover_a_cold_start():
    """Measured after a stop/start: 3.5 min to listening + ~1 min warm-up."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    start_period = int(re.search(r"HEALTHCHECK .*--start-period=(\d+)s", dockerfile).group(1))
    assert start_period >= 600
    app_sh = (root / "scripts" / "ec2" / "app.sh").read_text(encoding="utf-8")
    polls = int(re.search(r"for _ in \$\(seq 1 (\d+)\); do\n    status=", app_sh).group(1))
    assert polls * 5 >= 600
