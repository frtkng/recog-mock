"""Shared fixtures for the MVP2 tests: a fake NIM on a free port and synthetic images.

No GPU, no network beyond 127.0.0.1, no image files in the repository."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from cosmos_mvp import fake_nim
from cosmos_mvp.client import NimClient
from cosmos_mvp.config import Settings


def make_image(path: Path, size=(640, 360), fmt="PNG", colour=(200, 50, 50)) -> Path:
    im = Image.new("RGB", size, (90, 110, 130))
    ImageDraw.Draw(im).rectangle([size[0] // 3, size[1] // 4, size[0] // 2, size[1] * 3 // 4], fill=colour)
    im.save(path, format=fmt)
    return path


def image_bytes(size=(64, 48), fmt="PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(buf, format=fmt)
    return buf.getvalue()


@pytest.fixture(scope="session")
def fake_url():
    httpd, _ = fake_nim.serve("127.0.0.1", 0)
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


@pytest.fixture
def client(fake_url):
    return NimClient(fake_url, timeout_s=10)


@pytest.fixture
def settings(fake_url, tmp_path):
    return Settings(nim_url=fake_url, output_dir=tmp_path / "runs")


@pytest.fixture
def images(tmp_path):
    return {
        "real": make_image(tmp_path / "real.png"),
        "generated": make_image(tmp_path / "gen.jpg", fmt="JPEG", colour=(190, 60, 60)),
        "other_size": make_image(tmp_path / "big.png", size=(800, 450)),
    }
