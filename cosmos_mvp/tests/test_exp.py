"""MVP2.1 experiment framework: transforms, normalisation, trial expansion, runner, analysis."""

import json

import pytest
import yaml
from PIL import Image, ImageDraw

from cosmos_mvp.config import Settings
from cosmos_mvp.exp import analyze, normalize, runner, spec, transforms


# ------------------------------------------------------------------ transforms

def test_crop_then_resize_maps_back_to_original_pixels():
    im = Image.new("RGB", (400, 200), (90, 90, 90))
    v = transforms.apply(im, [{"op": "crop", "box": [0.5, 0.5, 1.0, 1.0]}, {"op": "resize", "long_side": 100}])
    assert v.image.size == (100, 50)
    assert v.to_original([0, 0, 100, 50]) == [200.0, 100.0, 400.0, 200.0]


def test_resize_never_upscales():
    v = transforms.apply(Image.new("RGB", (300, 200)), [{"op": "resize", "long_side": 1280}])
    assert v.image.size == (300, 200) and v.scale == (1.0, 1.0)


@pytest.mark.parametrize("mode", ["black", "fill", "inpaint"])
def test_occlusion_covers_the_requested_share_from_the_top(mode):
    im = Image.new("RGB", (200, 200), (30, 120, 200))
    ImageDraw.Draw(im).rectangle([50, 50, 149, 149], fill=(255, 255, 255))
    v = transforms.apply(im, [{"op": "occlude", "box": [0.25, 0.25, 0.75, 0.75], "frac": 0.5, "mode": mode}])
    assert v.log[-1]["covered_px"] == [50, 50, 150, 100]
    top, bottom = v.image.getpixel((100, 70)), v.image.getpixel((100, 130))
    assert bottom == (255, 255, 255)                       # lower half of the object kept
    assert top != (255, 255, 255)                          # upper half gone
    if mode == "black":
        assert top == (0, 0, 0)


def test_fade_touches_only_marking_paint_inside_the_region():
    im = Image.new("RGB", (200, 100), (100, 95, 90))       # asphalt
    ImageDraw.Draw(im).rectangle([90, 0, 110, 99], fill=(250, 250, 250))   # a white line
    ImageDraw.Draw(im).rectangle([0, 0, 30, 99], fill=(60, 160, 90))       # green paint
    region = [[[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]]
    v = transforms.apply(im, [{"op": "fade", "polygons": region, "strength": 1.0, "select": "paint"}])
    assert v.image.getpixel((100, 50))[0] < 150             # the line faded to the road colour
    assert v.image.getpixel((10, 50)) == (60, 160, 90)      # coloured paint untouched
    assert v.image.getpixel((60, 50)) == (100, 95, 90)      # asphalt untouched


# ------------------------------------------------------------------ normalisation

@pytest.mark.parametrize("text, spec_, value, kind", [
    ("not visible", {"type": "choice", "choices": ["visible", "not visible"]}, "not visible", "unable"),
    ("The line is solid.", {"type": "choice", "choices": ["solid", "dashed", "not visible"]}, "solid", "ok"),
    ("35 mph", {"type": "number", "choices": ["none", "uncertain"]}, 35, "ok"),
    ("There is no speed limit sign.", {"type": "number", "choices": ["none", "uncertain"],
                                       "aliases": {"no speed limit sign": "none"}}, "none", "ok"),
    ("The left boundary is white and the right is yellow.", {"type": "colour"}, "white", "ok"),
    ("The color cannot be determined from this image.", {"type": "colour"}, "uncertain", "unable"),
    ("No, there is no crosswalk.", {"type": "yes_no"}, "no", "ok"),
    ("There is a pedestrian crosswalk ahead.", {"type": "yes_no"}, "yes", "ok"),
    ('```json\n{"visible": true, "answer": "green", "evidence": "lamp"}\n```',
     {"type": "json", "field": "answer", "subtype": "choice", "choices": ["red", "green", "uncertain"]}, "green", "ok"),
    ("I think it is green", {"type": "json", "field": "answer", "subtype": "choice", "choices": ["green"]}, None, "parse_error"),
    ("<think>the lamp at the top</think>Red", {"type": "colour"}, "red", "ok"),
])
def test_normalisation(text, spec_, value, kind):
    out = normalize.normalise(text, spec_)
    assert out["value"] == value and out["kind"] == kind, out


# ------------------------------------------------------------------ specs

def test_committed_experiments_expand_to_unique_stable_trials():
    prompts, dataset = spec.load_prompts(), spec.load_dataset()
    names = sorted(p.stem for p in spec.CONFIG_DIR.glob("[A-Z]*_*.yaml"))
    assert {"A1_temperature", "B_vqa_formats", "C_resolution", "E1_blur"} <= set(names)
    for name in names:
        exp = spec.load_experiment(spec.CONFIG_DIR / f"{name}.yaml", prompts, dataset)
        t = spec.trials(exp)
        assert len({x["id"] for x in t}) == len(t), name
        assert t == spec.trials(exp)                              # deterministic
    a1 = spec.load_experiment(spec.CONFIG_DIR / "A1_temperature.yaml", prompts, dataset)
    first = spec.trials(a1)[:5]
    assert len({(x["image"], x["prompt"], x["condition"]) for x in first}) == 1   # blocked: same request back to back
    a2 = spec.load_experiment(spec.CONFIG_DIR / "A2_order.yaml", prompts, dataset)
    assert len({x["prompt"] for x in spec.trials(a2)[:5]}) > 1                     # interleaved


def test_candidate_ground_truth_is_never_scored():
    gt = {"img": {"k1": {"value": "white", "status": "candidate"}, "k2": {"value": "red", "status": "confirmed"},
                  "k3": {"value": 3, "status": "public"}}}
    assert spec.scorable_gt(gt, "img", "k1") is None
    assert spec.scorable_gt(gt, "img", "k2") == "red" and spec.scorable_gt(gt, "img", "k3") == 3
    committed = spec.load_gt()
    assert all(v.get("status") == "candidate" for img in ("niigata_road", "speed35") for v in committed[img].values())


# ------------------------------------------------------------------ runner + analysis (fake NIM)

@pytest.fixture
def tiny(tmp_path):
    samples = tmp_path / "samples"
    samples.mkdir()
    im = Image.new("RGB", (400, 300), (100, 100, 100))
    ImageDraw.Draw(im).rectangle([150, 100, 250, 200], fill=(200, 40, 40))
    im.save(samples / "a.png")
    sha = transforms.sha256((samples / "a.png").read_bytes())
    dataset = {"img_a": {"file": "a.png", "sha256": sha}}
    raw = {"id": "T_tiny", "params": {"temperature": 0.0, "max_tokens": 256},
           "cases": [{"image": "img_a", "prompts": ["crosswalk_present.b2", "g.car.g1"]}],
           "variants": {"orig": [], "half": [{"op": "crop", "box": [0.5, 0.0, 1.0, 1.0]}]},
           "conditions": {"t0": {}}, "repeats": 2, "order": "blocked"}
    path = tmp_path / "T_tiny.yaml"
    path.write_text(yaml.safe_dump(raw))
    prompts = spec.load_prompts()
    return spec.load_experiment(path, prompts, dataset), prompts, dataset, samples


def test_runner_records_everything_and_resumes(tiny, fake_url, tmp_path):
    exp, prompts, dataset, samples = tiny
    settings = Settings(nim_url=fake_url, output_dir=tmp_path / "out")
    out = runner.run(exp, prompts, dataset, samples, settings, tmp_path / "exp", "L1", allow_fake=True, log=lambda m: None)
    lines = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
    assert len(lines) == 8 and all(r["status"] == "ok" for r in lines)
    g = [r for r in lines if r["kind"] == "grounding" and r["variant"] == "half"][0]
    box = g["grounding"]["boxes"][0]
    assert box["bbox_orig"][0] >= 200                     # crop offset applied back to original pixels
    assert g["input"]["offset_to_original"] == [200.0, 0.0]
    half = [r for r in lines if r["variant"] == "half"]
    assert half[0]["first_request_for_input_in_session"] and not any(r["first_request_for_input_in_session"] for r in half[1:])
    m = json.loads((out / "manifest.json").read_text())
    assert m["fake"] is True and m["sessions"][0]["planned"] == 8 and m["app"]["git_commit"]
    # resume: nothing left to do
    runner.run(exp, prompts, dataset, samples, settings, tmp_path / "exp", "L1", allow_fake=True, log=lambda m: None)
    assert len((out / "results.jsonl").read_text().splitlines()) == 8
    with pytest.raises(RuntimeError):
        runner.run(exp, prompts, dataset, samples, settings, tmp_path / "exp", "L2", log=lambda m: None)  # fake refused

    summary = analyze.summarize(analyze.load_results([out]), {}, {pid: {"gt": p.gt} for pid, p in prompts.items()})
    vqa = [g for g in summary["groups"] if g["kind"] == "vqa"]
    assert vqa and all(g["n"] == 2 for g in vqa)
    sens = summary["sensitivity"]
    assert {s["variant"] for s in sens} == {"half"}
    assert any(r["kind"] == "grounding" for r in summary["by_condition"])


def test_match_iou():
    assert analyze.match_iou([[0, 0, 10, 10]], [[0, 0, 10, 10]]) == 1.0
    assert analyze.match_iou([[0, 0, 10, 10]], []) == 0.0
    assert analyze.match_iou([], []) is None
    assert analyze.match_iou([[0, 0, 10, 10], [20, 20, 30, 30]], [[20, 20, 30, 30]]) == 0.5
