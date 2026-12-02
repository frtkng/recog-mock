"""Static checks on the deployment files (review item #5/#6/#7/#9/#10).

Docker is not available in every test environment, so these tests read the
Dockerfile / compose file as text and assert the properties that matter.
They do not prove the image builds; see README "未確認事項".
"""

import re
from pathlib import Path

import pytest

from app.config import PINNED_MODEL_REVISION

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")


# ------------------------------------------------------- model revision (#5)

def test_dockerfile_bakes_the_same_revision_the_code_pins():
    match = re.search(r"^ARG MODEL_REVISION=([0-9a-f]+)\s*$", DOCKERFILE, re.M)
    assert match, "Dockerfile must declare ARG MODEL_REVISION=<sha>"
    assert match.group(1) == PINNED_MODEL_REVISION


def test_dockerfile_prefetch_passes_the_revision():
    assert "from_pretrained(m, revision=r)" in DOCKERFILE
    assert "RECOG_MODEL_REVISION=${MODEL_REVISION}" in DOCKERFILE


# ---------------------------------------------------------- git commit (#6)

def test_dockerfile_requires_and_embeds_the_git_commit():
    assert "ARG GIT_COMMIT" in DOCKERFILE
    assert "RECOG_GIT_COMMIT=${GIT_COMMIT}" in DOCKERFILE
    assert 'org.opencontainers.image.revision="${GIT_COMMIT}"' in DOCKERFILE
    # The build must refuse a missing / short commit.
    assert re.search(r"GIT_COMMIT.*grep -Eq '\^\[0-9a-f\]\{40\}\$'", DOCKERFILE, re.S)


def test_compose_requires_git_commit():
    assert "GIT_COMMIT: \"${GIT_COMMIT:?" in COMPOSE


def test_build_script_passes_commit_and_uid():
    script = (ROOT / "scripts" / "build_image.sh").read_text()
    assert "git rev-parse HEAD" in script
    assert "--build-arg GIT_COMMIT=" in script
    assert "--build-arg APP_UID=" in script


# ----------------------------------------------------------- GPU only (#7)

def test_dockerfile_defaults_to_gpu_required():
    assert re.search(r"RECOG_DEVICE=cuda\b", DOCKERFILE)
    assert re.search(r"RECOG_REQUIRE_GPU=1\b", DOCKERFILE)
    assert "--device\", \"auto\"" not in DOCKERFILE


def test_compose_requires_gpu():
    assert 'RECOG_REQUIRE_GPU: "1"' in COMPOSE
    assert 'RECOG_DEVICE: "cuda"' in COMPOSE
    assert "driver: nvidia" in COMPOSE and "capabilities: [gpu]" in COMPOSE


def test_image_ships_the_test_runner_for_the_deploy_gate():
    # docs/deploy_ec2.md runs `python -m pytest` inside the image (found missing on AWS).
    assert re.search(r"pip install .*-r requirements-dev\.txt", DOCKERFILE)
    assert "pytest==" in (ROOT / "requirements-dev.txt").read_text()
    # ...and after the model prefetch, so it never invalidates the weight layer.
    assert DOCKERFILE.index("requirements-dev.txt") > DOCKERFILE.index("prefetched")


def test_main_reads_require_gpu_from_env(monkeypatch):
    import main

    monkeypatch.setenv("RECOG_REQUIRE_GPU", "1")
    assert main.parse_args([]).require_gpu is True
    monkeypatch.setenv("RECOG_REQUIRE_GPU", "0")
    assert main.parse_args([]).require_gpu is False


def test_main_rejects_require_gpu_with_cpu(monkeypatch, tmp_path):
    import main

    monkeypatch.setattr(main, "OUTPUT_ROOT", tmp_path)
    monkeypatch.setattr(main, "load_detector", lambda *a, **k: pytest.fail("must not load the model"))
    assert main.main(["--require-gpu", "--device", "cpu"]) == 2


def test_main_reports_missing_gpu_as_error_without_cpu_fallback(monkeypatch, tmp_path, caplog):
    """Observed on AWS: a container started without --gpus must exit 2, never run on CPU."""
    import main

    calls = []

    def no_cuda(cfg):
        calls.append(cfg.device)
        raise RuntimeError("device='cuda' was requested but torch.cuda.is_available() is False.")

    monkeypatch.setattr(main, "OUTPUT_ROOT", tmp_path)
    monkeypatch.setattr(main, "load_detector", no_cuda)
    with caplog.at_level("ERROR"):
        assert main.main(["--require-gpu", "--device", "cuda"]) == 2
    assert calls == ["cuda"]                      # exactly one attempt, no CPU retry
    assert "CPU fallback is disabled" in caplog.text


def test_main_fails_fast_on_unwritable_outputs(monkeypatch, tmp_path):
    import main
    from app.housekeeping import OutputDirError

    def refuse(_):
        raise OutputDirError("nope")

    monkeypatch.setattr(main, "check_writable", refuse)
    monkeypatch.setattr(main, "load_detector", lambda *a, **k: pytest.fail("must not load the model"))
    assert main.main([]) == 3


# ------------------------------------------------- offline / data hygiene (#9)

def test_container_runs_offline():
    assert re.search(r"HF_HUB_OFFLINE=1\b", DOCKERFILE)
    assert re.search(r"TRANSFORMERS_OFFLINE=1\b", DOCKERFILE)
    assert 'HF_HUB_OFFLINE: "1"' in COMPOSE


def test_container_output_dir_and_temp_dir_are_owned_by_the_app_user():
    assert "RECOG_OUTPUT_DIR=/app/outputs" in DOCKERFILE
    assert "GRADIO_TEMP_DIR=/tmp/gradio" in DOCKERFILE
    assert re.search(r'chown -R "\$\{APP_UID\}:\$\{APP_GID\}" /app/outputs /app/samples /tmp/gradio', DOCKERFILE)
    assert "USER ${APP_UID}:${APP_GID}" in DOCKERFILE


def test_compose_binds_to_loopback_and_mounts_outputs_and_samples():
    assert '"127.0.0.1:7860:7860"' in COMPOSE
    assert "./outputs:/app/outputs" in COMPOSE
    assert "./samples:/app/samples" in COMPOSE


# ------------------------------------------- no account-specific data (#10)

_SKIP_DIRS = {".git", ".venv", "venv", "hf_cache", "outputs", "samples", "deploy", "__pycache__", ".pytest_cache"}
_TEXT_SUFFIXES = {".py", ".md", ".yml", ".yaml", ".toml", ".txt", ".sh", ".json", ".example", ".html", ".csv", ".log", ""}


def _repo_text_files():
    for path in ROOT.rglob("*"):
        if any(part in _SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        if path.is_file() and (path.suffix in _TEXT_SUFFIXES or path.name == "Dockerfile"):
            yield path


#: 12-digit numbers that are known not to be AWS account IDs.
_KNOWN_NON_ACCOUNT_NUMBERS = {
    "000000000785",  # COCO val2017 image id used by scripts/prepare_smoke_samples.py
}


@pytest.mark.parametrize("pattern, what", [
    (r"\b\d{12}\.signin\.aws\.amazon\.com", "account-specific sign-in URL"),
    (r"arn:aws:[a-z0-9-]*:[a-z0-9-]*:\d{12}:", "ARN with an account ID"),
    (r"(?<![0-9A-Za-z])\d{4}-?\d{4}-?\d{4}(?![0-9A-Za-z])", "12-digit account-ID-like number"),
    (r"\bAKIA[0-9A-Z]{16}\b", "AWS access key ID"),
    (r"\bsg-[0-9a-f]{8,17}\b", "security group ID"),
    (r"\bi-[0-9a-f]{17}\b", "instance ID"),
    (r"\b(?:vpc|subnet|vol|eni)-[0-9a-f]{8,17}\b", "VPC / subnet / volume / ENI ID"),
    (r"\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b|\bip-172-\d+-\d+-\d+\b", "private VPC address / host name"),
    (r"\bGPU-[0-9a-f]{8}-[0-9a-f]{4}-", "GPU UUID"),
])
def test_no_aws_account_specific_values_in_the_repo(pattern, what):
    hits = []
    for path in _repo_text_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for match in re.finditer(pattern, text):
            if match.group(0) in _KNOWN_NON_ACCOUNT_NUMBERS:
                continue
            hits.append(f"{path.relative_to(ROOT)}: {match.group(0)}")
    assert not hits, f"{what} found: {hits}"


def test_gitignore_excludes_environment_files():
    path = ROOT / ".gitignore"
    if not path.exists() and not (ROOT / ".git").exists():
        # Running inside the Docker image: VCS files are not copied in.
        # In a source checkout a missing .gitignore is still a failure.
        pytest.skip("not a source checkout (no .git / .gitignore)")
    gitignore = path.read_text()
    for entry in ("*.env", ".aws/", "*.pem", "*.tfvars"):
        assert entry in gitignore


# ------------------------------------------------ dependency pinning (reproducibility)

def _constraints() -> dict[str, str]:
    pins = {}
    for line in (ROOT / "constraints.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            pins[re.sub(r"[-_.]+", "-", name).lower()] = version
    return pins


def test_dockerfile_base_image_is_pinned_by_digest():
    assert re.search(r"^FROM python:3\.12-slim-bookworm@sha256:[0-9a-f]{64}$", DOCKERFILE, re.M)


def test_dockerfile_installs_every_requirement_file_with_the_constraints():
    installs = re.findall(r"pip install [^\n]*-r (requirements[\w-]*\.txt)[^\n]*", DOCKERFILE)
    assert sorted(installs) == ["requirements-dev.txt", "requirements.txt"]
    for line in re.findall(r"pip install [^\n]*-r requirements[^\n]*", DOCKERFILE):
        assert "-c constraints.txt" in line


def test_constraints_agree_with_the_direct_requirements():
    pins = _constraints()
    assert "pip" not in pins
    for req in ("requirements.txt", "requirements-dev.txt"):
        for line in (ROOT / req).read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if "==" in line:
                name, version = line.split("==", 1)
                assert pins.get(re.sub(r"[-_.]+", "-", name).lower()) == version, line


def test_installed_packages_match_the_constraints_inside_the_image():
    """Runs for real only inside the container: the rebuilt image must resolve to the lock."""
    import os
    from importlib import metadata

    if os.environ.get("RECOG_IN_CONTAINER") != "1":
        pytest.skip("only meaningful inside the Docker image")
    installed = {re.sub(r"[-_.]+", "-", d.metadata["Name"]).lower(): d.version for d in metadata.distributions()}
    installed.pop("pip", None)
    assert installed == _constraints()


# ------------------------------------------------------------- browser E2E selectors

def test_ui_defines_every_element_id_the_browser_e2e_uses():
    e2e = (ROOT / "scripts" / "e2e" / "browser_e2e.py").read_text(encoding="utf-8")
    ids = re.search(r"ELEMENT_IDS = \(([^)]*)\)", e2e).group(1)
    ui = (ROOT / "app" / "ui.py").read_text(encoding="utf-8")
    for elem_id in re.findall(r'"([\w-]+)"', ids):
        assert f'elem_id="{elem_id}"' in ui, elem_id


def test_constraints_file_is_clean_name_equals_version_lines():
    for line in (ROOT / "constraints.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*==\S+", line), repr(line)
