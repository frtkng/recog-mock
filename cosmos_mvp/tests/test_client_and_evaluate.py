"""Client, evaluation and storage against the fake NIM (no GPU)."""

import io
import json
import zipfile

import pytest

from cosmos_mvp.client import NimClient
from cosmos_mvp.config import InferenceParams
from cosmos_mvp.evaluate import ASSUMPTIONS, EvalRequest, evaluate
from cosmos_mvp.images import ImageError, load_image
from cosmos_mvp.store import FAKE_BANNER, list_runs, load_run, save_run
from cosmos_mvp.vqa import Question

from .conftest import image_bytes


def test_backend_is_identified_as_fake(client):
    info = client.describe()
    assert info.reachable and info.ready and info.fake
    assert "FAKE" in info.model and "FAKE NIM" in info.label


def test_unreachable_nim_is_reported_not_raised():
    info = NimClient("http://127.0.0.1:9", timeout_s=2).describe()
    assert not info.reachable and info.error


def test_request_is_one_image_one_prompt_and_is_recorded_without_pixels(client):
    img = load_image(data=image_bytes(), name="x.png")
    resp = client.chat(img, "Describe.", InferenceParams())
    assert resp.ok
    content = resp.request["messages"][0]["content"]
    assert len(resp.request["messages"]) == 1 and [c["type"] for c in content] == ["image_url", "text"]
    assert "base64" not in json.dumps(resp.request) and img.sha256 in content[0]["image_url"]["url"]
    # Official cookbook defaults reach the request.
    for k, v in {"max_tokens": 4096, "temperature": 0.7, "top_p": 0.8, "top_k": 20, "seed": 0,
                 "repetition_penalty": 1.0, "presence_penalty": 0.0}.items():
        assert resp.request[k] == v
    assert resp.request["chat_template_kwargs"] == {"enable_thinking": False}


@pytest.mark.parametrize("target, status", [("error500", 500), ("error422", 422)])
def test_http_errors_are_api_errors(client, target, status):
    img = load_image(data=image_bytes())
    resp = client.chat(img, f"Locate the accurate bounding box of every {target} in the image.", InferenceParams())
    assert not resp.ok and resp.error["kind"] == "http" and resp.error["status"] == status


def test_connection_error_kind():
    img = load_image(data=image_bytes())
    resp = NimClient("http://127.0.0.1:9", timeout_s=2).chat(img, "x", InferenceParams())
    assert not resp.ok and resp.error["kind"] in ("connection", "timeout")


def test_only_png_and_jpeg_are_accepted(tmp_path):
    load_image(data=image_bytes(fmt="JPEG"))
    with pytest.raises(ImageError):
        load_image(data=image_bytes(fmt="GIF"))
    with pytest.raises(ImageError):
        load_image(data=b"not an image")
    mpo = io.BytesIO()
    from PIL import Image
    Image.new("RGB", (32, 24)).save(mpo, format="MPO", save_all=True, append_images=[Image.new("RGB", (8, 6))])
    img = load_image(data=mpo.getvalue())
    assert img.format == "MPO" and img.mime == "image/jpeg" and img.size == (32, 24)


def test_params_ranges():
    with pytest.raises(ValueError):
        InferenceParams(temperature=3).validate()
    with pytest.raises(ValueError):
        InferenceParams(top_p=0).validate()
    with pytest.raises(ValueError):
        InferenceParams(top_k=0).validate()
    assert "thinking_token_budget" in InferenceParams(enable_thinking=True).request_fields()
    assert "seed" not in InferenceParams(seed=None).request_fields()


class SpyClient(NimClient):
    """Records every chat call to prove the images never share a request."""

    def __init__(self, url):
        super().__init__(url, timeout_s=10)
        self.calls = []

    def chat(self, image, prompt, params, response_format=None):
        self.calls.append((image.sha256, prompt, params))
        return super().chat(image, prompt, params, response_format)


def _pair(settings, images, targets, questions=(), repeat=1, gen_key="generated"):
    client = SpyClient(settings.nim_url)
    imgs = {"real": load_image(images["real"]), "generated": load_image(images[gen_key])}
    req = EvalRequest(list(targets), [Question(None, q, None, "Do not guess.") for q in questions], repeat=repeat)
    run = evaluate(client, imgs, req, client.describe(), settings, {"real": {"scene_id": "s1"}})
    return run, imgs, client


def test_pair_evaluates_each_image_independently_with_identical_prompts_and_params(settings, images):
    run, imgs, client = _pair(settings, images, ["person", "nothing"], ["How many pedestrians?"])
    real = [(p, par) for sha, p, par in client.calls if sha == imgs["real"].sha256]
    gen = [(p, par) for sha, p, par in client.calls if sha == imgs["generated"].sha256]
    assert len(real) == len(gen) == 3 and real == gen
    assert run["mode"] == "pair" and run["fake"] is True and run["source"] == "inference"
    assert run["images"]["real"]["metadata"] == {"scene_id": "s1"}
    assert run["assumptions"] == ASSUMPTIONS


def test_same_resolution_single_targets_get_geometry_generated_minus_real(settings, images):
    run, _, _ = _pair(settings, images, ["person", "nothing", "two", "garbage"])
    t = {c["target"]: c for c in run["comparison"]["per_repeat"][0]["targets"]}
    assert t["person"]["outcome"] == "both" and t["person"]["geometry"] == "computed"
    assert 0.0 <= t["person"]["iou"] <= 1.0 and t["person"]["center_dx_px"] is not None
    assert t["nothing"]["outcome"] == "neither"
    assert t["two"]["geometry"] == "ambiguous" and t["two"]["iou"] is None
    assert t["garbage"]["outcome"] == "excluded" and "parse_error" in t["garbage"]["excluded_reason"]
    assert run["comparison"]["per_repeat"][0]["summary"] == {"both": 2, "real_only": 0, "gen_only": 0,
                                                             "neither": 1, "excluded": 1}


def test_different_resolution_never_gets_geometry(settings, images):
    run, _, _ = _pair(settings, images, ["person"], gen_key="other_size")
    c = run["comparison"]
    assert c["same_resolution"] is False
    t = c["per_repeat"][0]["targets"][0]
    assert t["outcome"] == "both" and t["geometry"] == "resolution_mismatch"
    assert t["iou"] is None and t["center_dx_px"] is None


def test_repeats_are_kept_separately(settings, images):
    run, _, client = _pair(settings, images, ["person"], ["Q?"], repeat=3)
    assert len(client.calls) == 2 * 2 * 3
    assert [g["repeat"] for g in run["results"]["real"]["grounding"]] == [0, 1, 2]
    assert len(run["comparison"]["per_repeat"]) == 3


def test_saved_run_has_manifest_csv_images_zip_and_reloads_as_saved(settings, images):
    run, imgs, _ = _pair(settings, images, ["person", "absent"], ["How many pedestrians?"])
    d = save_run(run, imgs, settings.output_dir)
    m = json.loads((d / "manifest.json").read_text())
    for key in ("run_id", "created_at", "backend", "request", "images", "results", "app", "environment",
                "comparison", "assumptions", "artifacts"):
        assert key in m
    assert m["request"]["params"]["temperature"] == 0.7
    assert m["images"]["real"]["sha256"] == imgs["real"].sha256
    assert m["results"]["real"]["grounding"][0]["response"]["body"]["model"]   # raw response kept
    for name in ("boxes.csv", "vqa.csv", "comparison.csv", "raw_responses.jsonl", "images/real_annotated.png",
                 "images/real_preview.jpg"):
        assert (d / name).exists(), name
    with zipfile.ZipFile(d / f"{run['run_id']}.zip") as z:
        assert f"{run['run_id']}/manifest.json" in z.namelist()
    loaded, _ = load_run(settings.output_dir, run["run_id"])
    assert loaded["source"] == "saved"
    assert list_runs(settings.output_dir)[0]["run_id"] == run["run_id"]
    with pytest.raises(ValueError):
        load_run(settings.output_dir, "../etc")


def test_fake_results_are_stamped_on_the_saved_image(settings, images):
    from PIL import Image
    run, imgs, _ = _pair(settings, images, ["person"])
    d = save_run(run, imgs, settings.output_dir)
    with Image.open(d / "images/real_annotated.png") as im:
        assert im.convert("RGB").getpixel((2, 2)) == (0xB0, 0x00, 0x20)   # red FAKE banner
    assert FAKE_BANNER.startswith("FAKE NIM")


def test_request_validation(settings):
    with pytest.raises(ValueError):
        EvalRequest([], []).validate()
    with pytest.raises(ValueError):
        EvalRequest(["car"], [], repeat=0).validate()
    with pytest.raises(ValueError):
        EvalRequest(["car"], [], grounding_mode="x").validate()


def test_exif_rotated_jpeg_uses_the_displayed_size_and_orientation():
    """The NIM applies the EXIF orientation (observed on AWS): sizes and drawing follow it."""
    from PIL import Image
    from cosmos_mvp.images import draw_boxes
    raw = Image.new("RGB", (400, 200), (0, 0, 0))
    raw.paste((255, 0, 0), (0, 0, 40, 200))            # red strip on the stored image's left edge
    exif = Image.Exif()
    exif[0x0112] = 6                                   # rotate 90 deg clockwise for display
    buf = io.BytesIO()
    raw.save(buf, format="JPEG", exif=exif.tobytes(), quality=95)
    img = load_image(data=buf.getvalue())
    assert (img.width, img.height) == (200, 400) and img.exif_orientation == 6
    d = img.describe()
    assert (d["stored_width"], d["stored_height"]) == (400, 200)
    with Image.open(io.BytesIO(draw_boxes(img, []))) as out:
        assert out.size == (200, 400)
        r, g, b = out.convert("RGB").getpixel((100, 10))
        assert r > 200 and g < 60                      # the strip is now at the top


def test_backend_records_the_selected_profile_not_the_whole_manifest(fake_url, monkeypatch):
    import yaml
    client = NimClient(fake_url, timeout_s=10)
    doc = {"release": "2.2.0", "profiles": [{"id": "p1", "tags": {"precision": "fp8"}},
                                            {"id": "p2", "tags": {"precision": "bf16"}}]}
    raw = json.dumps({"manifest_file": yaml.safe_dump(doc)}).encode()
    calls = []
    real_request = client._request

    def fake_request(method, path, payload, timeout):
        if path == "/v1/manifest":
            calls.append(path)
            return 200, raw, 0.0, None
        return real_request(method, path, payload, timeout)

    monkeypatch.setattr(client, "_request", fake_request)
    info = client.profile({"selectedModelProfileId": "p1"}, {"release": "2.2.0"})
    assert info["selected_profile_tags"] == {"precision": "fp8"} and info["release"] == "2.2.0"
    assert info["manifest_bytes"] == len(raw) and len(info["manifest_sha256"]) == 64
    client.profile({"selectedModelProfileId": "p1"}, {"release": "2.2.0"})
    assert calls == ["/v1/manifest"]                     # fetched once per NIM start
    assert "manifest" not in client.describe().to_dict()  # never the whole document


def test_output_cut_at_max_tokens_is_truncated_not_counted(settings, images):
    run, _, _ = _pair(settings, images, ["truncate", "person"])
    g = run["results"]["real"]["grounding"][0]
    assert g["status"] == "truncated" and "max_tokens" in g["detail"] and g["boxes"]
    t = {c["target"]: c for c in run["comparison"]["per_repeat"][0]["targets"]}
    assert t["truncate"]["outcome"] == "excluded" and "truncated" in t["truncate"]["excluded_reason"]
    assert t["truncate"]["real_count"] is None
