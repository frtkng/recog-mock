"""Pinned model revision and app git commit in the manifest (review item #5/#6)."""

import pytest

from app import config
from app.config import (
    MODEL_REVISION,
    PINNED_MODEL_REVISION,
    EvalConfig,
    InferenceConfig,
    app_git_info,
    build_manifest,
    is_commit_sha,
    offline_settings,
)

SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize("value, ok", [
    (SHA, True),
    (PINNED_MODEL_REVISION, True),
    ("main", False),
    ("v1.0", False),
    (SHA[:12], False),
    (SHA.upper(), False),
    ("", False),
    (None, False),
])
def test_is_commit_sha(value, ok):
    assert is_commit_sha(value) is ok


def test_default_model_revision_is_the_pinned_sha():
    assert is_commit_sha(PINNED_MODEL_REVISION)
    assert MODEL_REVISION == PINNED_MODEL_REVISION
    assert InferenceConfig().revision == PINNED_MODEL_REVISION


def test_inference_config_refuses_a_branch_name():
    with pytest.raises(ValueError, match="40-hex commit SHA"):
        InferenceConfig(revision="main")


def test_env_override_must_also_be_a_sha(monkeypatch):
    monkeypatch.setenv("RECOG_MODEL_REVISION", "main")
    with pytest.raises(ValueError, match="not a 40-hex commit SHA"):
        config._resolve_model_revision()
    monkeypatch.setenv("RECOG_MODEL_REVISION", SHA)
    assert config._resolve_model_revision() == SHA
    monkeypatch.delenv("RECOG_MODEL_REVISION")
    assert config._resolve_model_revision() == PINNED_MODEL_REVISION


def test_git_commit_from_image_env_wins(monkeypatch):
    monkeypatch.setenv("RECOG_GIT_COMMIT", SHA)
    monkeypatch.setenv("RECOG_IN_CONTAINER", "1")
    info = app_git_info()
    assert info == {"commit": SHA, "source": "image", "is_full_sha": True, "dirty": None}


@pytest.mark.parametrize("placeholder", ["", "unknown", "none"])
def test_placeholder_git_env_falls_back_to_git(monkeypatch, placeholder):
    monkeypatch.setenv("RECOG_GIT_COMMIT", placeholder)
    monkeypatch.setattr(config, "_git", lambda *a: SHA if a[0] == "rev-parse" else "")
    info = app_git_info()
    assert info["commit"] == SHA
    assert info["source"] == "git"
    assert info["dirty"] is False


def test_git_dirty_tree_is_reported(monkeypatch):
    monkeypatch.delenv("RECOG_GIT_COMMIT", raising=False)
    monkeypatch.setattr(config, "_git", lambda *a: SHA if a[0] == "rev-parse" else " M app/x.py")
    assert app_git_info()["dirty"] is True


def test_no_git_and_no_env_gives_none(monkeypatch):
    monkeypatch.delenv("RECOG_GIT_COMMIT", raising=False)
    monkeypatch.setattr(config, "_git", lambda *a: None)
    assert app_git_info()["commit"] is None


def test_manifest_records_commit_and_model_revision_top_level(monkeypatch):
    monkeypatch.setenv("RECOG_GIT_COMMIT", SHA)
    m = build_manifest(InferenceConfig(), EvalConfig())
    assert m["app_git_commit"] == SHA
    assert m["model_revision"] == PINNED_MODEL_REVISION
    assert m["runtime"]["git_commit"] == SHA
    assert m["runtime"]["git"]["is_full_sha"] is True
    assert m["eval_config"]["single_target_mode"] is True


def test_offline_settings_snapshot(monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    snap = offline_settings()
    assert snap["offline"] is True
    assert snap["HF_HUB_OFFLINE"] == "1"
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    assert offline_settings()["offline"] is False
