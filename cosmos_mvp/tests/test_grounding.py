"""Grounding prompt, official schema, parsing and 0..1000 -> pixel conversion."""

import pytest

from cosmos_mvp.grounding import (
    DEFAULT_TEMPLATE, GROUNDING_SCHEMA, build_prompt, first_json_value, parse_grounding,
    response_format, split_reasoning,
)

W, H = 1920, 1080


def test_official_format_is_converted_to_pixels_of_the_original_image():
    p = parse_grounding('[{"bbox_2d": [100, 250, 600, 1000], "label": "person"}]', "person", W, H)
    assert p.status == "detected"
    b = p.boxes[0]
    assert b.valid and b.raw_label == "person"
    assert b.bbox_norm == [100, 250, 600, 1000]
    assert b.bbox_px == [192.0, 270.0, 1152.0, 1080.0]   # x/1000*W, y/1000*H


@pytest.mark.parametrize("text", [
    '```json\n[{"bbox_2d": [1, 2, 3, 4], "label": "car"}]\n```',
    'Here you go: [{"bbox_2d": [1, 2, 3, 4], "label": "car"}] done',
    '<think>looking at the left lane</think>\n[{"bbox_2d": [1, 2, 3, 4], "label": "car"}]',
    '{"boxes": [{"bbox": [1, 2, 3, 4], "category": "car"}]}',
    '{"bbox_2d": [1, 2, 3, 4], "label": "car"}',
    '[1, 2, 3, 4]',
])
def test_answer_shapes_that_carry_one_box(text):
    _, answer = split_reasoning(text)
    p = parse_grounding(answer, "car", W, H)
    assert p.status == "detected", p.detail
    assert len(p.valid_boxes) == 1


def test_reasoning_is_split_from_the_answer():
    reasoning, answer = split_reasoning("<think>step 1</think>\n<answer>[]</answer>")
    assert reasoning == "step 1"
    assert answer == "[]"


@pytest.mark.parametrize("text, status", [
    ("[]", "none_detected"),
    ('{"boxes": []}', "none_detected"),
    ("There is no traffic light in the image.", "absent_answer"),
    ("No pedestrians are visible.", "absent_answer"),
    ("I cannot determine that from this image.", "unable"),
    ("Some boxes, roughly in the middle.", "parse_error"),
    ('{"answer": "a car"}', "parse_error"),
])
def test_no_detection_absence_inability_and_parse_errors_are_distinct(text, status):
    assert parse_grounding(text, "x", W, H).status == status


def test_out_of_range_coordinates_are_not_converted_or_guessed():
    p = parse_grounding('[{"bbox_2d": [100, 200, 1500, 900], "label": "car"}]', "car", W, H)
    assert p.status == "parse_error"
    assert p.boxes[0].valid is False
    assert p.boxes[0].bbox_px is None
    assert "outside 0..1000" in p.boxes[0].issue


def test_inverted_box_is_flagged_not_swapped():
    p = parse_grounding('[{"bbox_2d": [600, 200, 100, 900], "label": "car"},'
                        ' {"bbox_2d": [1, 2, 3, 4], "label": "car"}]', "car", W, H)
    assert p.status == "detected"
    assert [b.valid for b in p.boxes] == [False, True]
    assert p.boxes[0].bbox_px is None


def test_no_confidence_is_invented():
    p = parse_grounding('[{"bbox_2d": [1, 2, 3, 4], "label": "car"}]', "car", W, H)
    assert not any("score" in k or "conf" in k for k in p.boxes[0].__dict__)


def test_first_json_value_skips_broken_brackets():
    assert first_json_value("[broken {\"a\": 1}") == {"a": 1}
    with pytest.raises(ValueError):
        first_json_value("no json")


def test_prompt_template():
    assert build_prompt(" traffic light ") == DEFAULT_TEMPLATE.replace("{target}", "traffic light")
    assert build_prompt("person").startswith("Locate the accurate bounding box")   # official wording
    with pytest.raises(ValueError):
        build_prompt("  ")
    with pytest.raises(ValueError):
        build_prompt("car", "no placeholder")


def test_schema_modes():
    assert response_format("prompt") is None
    official = response_format("schema")["json_schema"]
    assert official["name"] == "grounding_boxes"
    assert official["schema"]["minItems"] == 1          # official: cannot express "none"
    assert response_format("schema_allow_empty")["json_schema"]["schema"]["minItems"] == 0
    assert GROUNDING_SCHEMA["minItems"] == 1             # the module constant is never mutated
    item = GROUNDING_SCHEMA["items"]["properties"]["bbox_2d"]
    assert (item["items"]["minimum"], item["items"]["maximum"], item["minItems"], item["maxItems"]) == (0, 1000, 4, 4)
    with pytest.raises(ValueError):
        response_format("bogus")
