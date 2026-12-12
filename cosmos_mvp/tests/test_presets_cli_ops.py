"""Presets, CLI, and the static checks of the MVP2 deployment files."""

import json
import re
from pathlib import Path

import pytest

from cosmos_mvp import cli
from cosmos_mvp.config import DEFAULT_PRESETS_DIR
from cosmos_mvp.vqa import PresetError, load_presets

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "cosmos_mvp" / "ops"
#: Inside the app image only cosmos_mvp/, app/metrics.py and constraints.txt exist.
needs_checkout = pytest.mark.skipif(not (ROOT / "scripts" / "aws").is_dir(),
                                    reason="repository files are not in the app image")


# ------------------------------------------------------------------ presets

def test_default_presets_cover_the_specified_categories():
    cat = load_presets(DEFAULT_PRESETS_DIR)
    ids = [c.id for c in cat.categories]
    assert ids == ["pedestrians", "vehicles", "turn_signals", "brake_lights", "lane_markings",
                   "road_markings", "traffic_signs", "traffic_lights"]
    counts = {c.id: len(c.questions) for c in cat.categories}
    assert counts == {"pedestrians": 9, "vehicles": 8, "turn_signals": 4, "brake_lights": 4,
                      "lane_markings": 11, "road_markings": 10, "traffic_signs": 10, "traffic_lights": 8}
    for c in cat.categories:
        for q in c.questions:
            assert cat.common_instruction in q.prompt()          # never guess, observed vs inferred
    lamp = cat.question("sig.left_on").prompt()
    for state in ("illuminated", "not illuminated", "not visible", "uncertain"):
        assert state in lamp
    assert "must not be reported as" in cat.question("brk.on").prompt()


def test_a_new_file_adds_a_category_without_code(tmp_path):
    (tmp_path / "a.yaml").write_text((DEFAULT_PRESETS_DIR / "vqa_presets.yaml").read_text())
    (tmp_path / "b.yaml").write_text("categories:\n  - id: weather\n    title: Weather\n"
                                     "    questions:\n      - {id: wx.rain, text: \"Is it raining?\"}\n")
    cat = load_presets(tmp_path)
    assert cat.categories[-1].id == "weather"
    assert cat.question("wx.rain").instruction.startswith("Answer only from")


def test_duplicate_ids_are_rejected(tmp_path):
    (tmp_path / "a.yaml").write_text("categories:\n  - id: x\n    questions:\n      - {id: q1, text: A?}\n"
                                     "  - id: y\n    questions:\n      - {id: q1, text: B?}\n")
    with pytest.raises(PresetError):
        load_presets(tmp_path)


def test_edited_preset_becomes_free_form_but_keeps_the_common_instruction():
    cat = load_presets(DEFAULT_PRESETS_DIR)
    assert cat.resolve("How many pedestrians are visible?").id == "ped.count"
    q = cat.resolve("How many pedestrians are on the left?")
    assert q.id is None and cat.common_instruction in q.prompt()


# ------------------------------------------------------------------ CLI

def test_cli_pair_and_exit_codes(fake_url, images, tmp_path, capsys):
    rc = cli.main(["--nim-url", fake_url, "--out", str(tmp_path / "o"), "pair", str(images["real"]),
                   str(images["generated"]), "--targets", "person,nothing", "--preset", "ped.count",
                   "-q", "Is it raining?", "--meta", "real.scene_id=s1"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["fake"] is True and out["comparison"]["both"] == 1
    assert Path(out["zip"]).exists()
    rc = cli.main(["--nim-url", fake_url, "--out", str(tmp_path / "o"), "single", str(images["real"]),
                   "--targets", "error500"])
    assert rc == 1                                           # API error reported by the exit code
    capsys.readouterr()
    bad = tmp_path / "x.png"
    bad.write_text("not an image")
    assert cli.main(["--nim-url", fake_url, "single", str(bad), "--targets", "car"]) == 2


# ------------------------------------------------------------------ deployment files

def test_nim_is_pinned_to_a_version_and_runs_the_nano_reasoner():
    conf = dict(re.findall(r"^([A-Z_]+)=(\S*)", (OPS / "nim.conf").read_text(), re.M))
    assert re.fullmatch(r"nvcr\.io/nim/nvidia/cosmos3:\d+\.\d+\.\d+", conf["NIM_IMAGE"])
    assert conf["NIM_MODEL_TYPE"] == "reasoner" and conf["NIM_MODEL_VARIANT"] == "nano"
    assert conf["NIM_IMAGE_DIGEST"] == "" or re.fullmatch(r"sha256:[0-9a-f]{64}", conf["NIM_IMAGE_DIGEST"])


def test_compose_publishes_on_loopback_only_and_keeps_the_cache():
    compose = (OPS / "compose.yml").read_text()
    ports = re.findall(r'^\s+- "([^"]+:\d+:\d+)"', compose, re.M)
    assert ports and all(p.startswith("127.0.0.1:") for p in ports)
    assert "/opt/nim/.cache" in compose
    assert "compute,utility,video" in compose          # the Reasoner needs NVDEC
    assert re.search(r"^\s+- NGC_API_KEY$", compose, re.M)   # pass-through, no value in the file


@needs_checkout
def test_ngc_key_never_lands_on_disk_or_in_arguments():
    setup = (OPS / "ec2" / "setup.sh").read_text()
    stack = (OPS / "ec2" / "stack.sh").read_text()
    assert "--password-stdin" in setup and "docker logout nvcr.io" in setup
    for text in (setup, stack):
        assert "--with-decryption" in text
        assert not re.search(r"echo \"?\$\{?(key|NGC_API_KEY)", text)
    aws = (ROOT / "scripts" / "aws" / "recog-aws.sh").read_text()
    body = re.search(r"^cmd_ngc_key\(\) \{\n(.*?)^\}", aws, re.S | re.M).group(1)
    assert "read -rsp" in body and '--value "file://$f"' in body and 'rm -f "$f"' in body
    assert "SecureString" in body


@needs_checkout
def test_aws_script_keeps_mvp1_defaults_and_cleans_up_mvp2_resources():
    aws = (ROOT / "scripts" / "aws" / "recog-aws.sh").read_text()
    for line in (': "${HOST_SETUP_SCRIPT:=scripts/ec2/setup.sh}"', ': "${HOST_APP_SCRIPT:=scripts/ec2/app.sh}"',
                 ': "${HOST_SMOKE_SCRIPT:=scripts/ec2/smoke.sh}"', ': "${NGC_KEY_PARAM:=}"'):
        assert line in aws
    down = re.search(r"^cmd_down\(\) \{\n(.*?)^\}", aws, re.S | re.M).group(1)
    assert "delete-role-policy" in down and "delete-parameter" in down and "NGC param" in down
    up = re.search(r"^cmd_up\(\) \{\n(.*?)^\}", aws, re.S | re.M).group(1)
    assert '"Action\\":\\"ssm:GetParameter\\"' in up and "parameter$NGC_KEY_PARAM" in up


@needs_checkout
def test_app_image_matches_mvp1_base_and_pins():
    docker = (OPS / "Dockerfile").read_text()
    mvp1 = (ROOT / "Dockerfile").read_text()
    base = re.search(r"^FROM (\S+)$", docker, re.M).group(1)
    assert base == re.search(r"^FROM (\S+)$", mvp1, re.M).group(1) and "@sha256:" in base
    assert "-c constraints.txt" in docker and "RECOG_GIT_COMMIT" in docker
    pins = {}
    for line in (ROOT / "constraints.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            n, v = line.split("==", 1)
            pins[re.sub(r"[-_.]+", "-", n).lower()] = v
    for line in (ROOT / "cosmos_mvp" / "requirements.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            n, v = line.split("==", 1)
            assert pins[re.sub(r"[-_.]+", "-", n).lower()] == v, line


@needs_checkout
def test_mvp1_image_does_not_include_mvp2():
    mvp1 = (ROOT / "Dockerfile").read_text()
    assert "cosmos_mvp" not in mvp1


def test_degradations_keep_the_resolution(tmp_path):
    from PIL import Image
    from cosmos_mvp.samples import SAMPLES, degrade
    from .conftest import make_image
    src = make_image(tmp_path / "s.png", size=(320, 200))
    for i, kw in enumerate(({"blur": 3}, {"contrast": 0.5}, {"saturation": 0},
                            {"covers": [(100, 50, 160, 150)]}, {"covers": [(100, 50, 160, 150)], "partial": True})):
        out = degrade(src, tmp_path / f"d{i}.png", **kw)
        with Image.open(out) as im:
            assert im.size == (320, 200)
    with Image.open(tmp_path / "d3.png") as full, Image.open(tmp_path / "d4.png") as half:
        assert full.getpixel((130, 140)) != (200, 50, 50)      # object gone
        assert half.getpixel((130, 140)) == (200, 50, 50)      # lower half kept
    assert len({s.key for s in SAMPLES}) == len(SAMPLES)
    assert all(len(s.sha256) == 64 and s.license.startswith("CC") for s in SAMPLES)


def test_ui_defines_every_element_id_the_browser_e2e_uses():
    import ast
    src = (ROOT / "cosmos_mvp" / "e2e_browser.py").read_text()
    ids = next(ast.literal_eval(n.value) for n in ast.parse(src).body
               if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "ELEMENT_IDS")
    ui = (ROOT / "cosmos_mvp" / "ui.py").read_text()
    missing = [i for i in ids if f'elem_id="{i}"' not in ui]
    assert not missing, missing


def test_ui_builds_with_an_unreachable_nim(tmp_path):
    """Catches Gradio API changes (component arguments) without a browser."""
    from cosmos_mvp.config import Settings
    from cosmos_mvp.ui import backend_markdown, build_ui
    from cosmos_mvp.client import NimClient
    demo = build_ui(Settings(nim_url="http://127.0.0.1:9", output_dir=tmp_path))
    assert type(demo).__name__ == "Blocks"
    assert "unreachable" in backend_markdown(NimClient("http://127.0.0.1:9", 1).describe())


@pytest.mark.skipif(not (ROOT / "docs" / "mvp2" / "evidence" / "verify_summary.json").exists(),
                    reason="docs/ is not in the app image")
def test_report_builds_from_the_committed_verification_output(tmp_path):
    from cosmos_mvp import report
    assert report.main(["--out", str(tmp_path)]) == 0
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    for anchor in ("findings", "official", "grounding", "vqa", "degrade", "repeat", "orientation", "app", "license"):
        assert f'id="{anchor}"' in page
    assert "shibuya" not in " ".join(p.name for p in (tmp_path / "assets").glob("*"))   # faces on billboards
    assert "正式な性能評価ではない" in page and "Claude" in page                        # how to read the marks
    committed = ROOT / "docs" / "mvp2" / "report" / "assets"
    assert not any("shibuya" in p.name for p in committed.glob("*"))
