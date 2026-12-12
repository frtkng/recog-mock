"""2D grounding: prompt, official output schema, parsing and coordinate conversion.

Official sources (recorded in docs/mvp2/design.md):
* Prompt style: "Locate the accurate bounding box of the load as a whole. Return a json."
  (cosmos-framework reasoner_cases.yaml ``grounding_2d`` / vLLM notebook).
* Output: a JSON array of ``{"bbox_2d": [x1, y1, x2, y2], "label": str}``, integers
  normalized to 0..1000 per axis, origin top-left (``grounding_boxes`` schema in
  examples/reasoner.py; NIM reasoning.html).
* Parsing: text after the last ``</think>``, first complete JSON value from the
  earliest ``[`` / ``{`` (``parse_structured_content`` in examples/reasoner.py).

The model gives no confidence; none is invented here.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

#: The official ``grounding_boxes`` schema (examples/reasoner.py), verbatim in content.
GROUNDING_SCHEMA: dict = {
    "type": "array",
    "minItems": 1,
    "items": {
        "type": "object",
        "properties": {
            "bbox_2d": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 1000},
                        "minItems": 4, "maxItems": 4},
            "label": {"type": "string", "minLength": 1},
        },
        "required": ["bbox_2d", "label"],
        "additionalProperties": False,
    },
}

#: Default prompt. The first sentence follows the official example; the second is ours,
#: so that "nothing there" has a parseable answer ([]) instead of a forced box.
DEFAULT_TEMPLATE = (
    "Locate the accurate bounding box of every {target} in the image. Return a json. "
    "If there is no {target} in the image, return an empty json list []."
)

#: Statuses, in the order the UI explains them.
STATUSES = {
    "detected": "valid JSON with at least one valid box",
    "none_detected": "valid JSON with no box (normal no-detection, e.g. [])",
    "absent_answer": "no JSON; the text says the object is not there (keyword heuristic)",
    "unable": "no JSON; the text says it cannot tell (keyword heuristic)",
    "parse_error": "no usable JSON / no valid box in the answer",
    "truncated": "the output hit max_tokens, so the JSON is incomplete (boxes kept for inspection, not counted)",
    "api_error": "the request failed (connection, timeout, HTTP error)",
}
BOX_KEYS = ("bbox_2d", "bbox", "box", "bounding_box")
LABEL_KEYS = ("label", "category", "name", "class")
LIST_KEYS = ("boxes", "objects", "detections", "results", "bboxes", "items")

_ABSENT = re.compile(
    r"\b(there (is|are) no|no \w+( \w+)? (is|are) (visible|present|seen)|not (present|visible|found|seen)|"
    r"does not (contain|show|appear)|doesn't (contain|show|appear)|none (is|are|visible)|cannot find any|"
    r"no (visible )?\w+ in (the|this) image)\b", re.I)
_UNABLE = re.compile(r"\b(cannot|can't|unable to|not able to|impossible to) (determine|tell|identify|locate|see)\b"
                     r"|\b(unclear|uncertain|not sure)\b", re.I)


@dataclass
class GroundedBox:
    label: str
    raw_label: str | None
    bbox_norm: list[float] | None   # as returned (0..1000)
    bbox_px: list[float] | None     # in pixels of the original image (valid boxes only)
    valid: bool
    issue: str | None = None


@dataclass
class GroundingParse:
    status: str
    boxes: list[GroundedBox] = field(default_factory=list)
    detail: str = ""
    json_value: Any = None

    @property
    def valid_boxes(self) -> list[GroundedBox]:
        return [b for b in self.boxes if b.valid]

    def to_dict(self) -> dict:
        return asdict(self)


def build_prompt(target: str, template: str = DEFAULT_TEMPLATE) -> str:
    target = target.strip()
    if not target:
        raise ValueError("empty grounding target")
    if "{target}" not in template:
        raise ValueError("the grounding template must contain {target}")
    return template.replace("{target}", target)


def response_format(mode: str) -> dict | None:
    """Guided-decoding request field for a grounding mode (config.GROUNDING_MODES)."""
    if mode == "prompt":
        return None
    schema = copy.deepcopy(GROUNDING_SCHEMA)
    if mode == "schema_allow_empty":
        schema["minItems"] = 0
    elif mode != "schema":
        raise ValueError(f"unknown grounding mode {mode!r}")
    return {"type": "json_schema", "json_schema": {"name": "grounding_boxes", "schema": schema}}


def split_reasoning(text: str | None) -> tuple[str, str]:
    """(reasoning, answer): the answer is the text after the last ``</think>``;
    an ``<answer>...</answer>`` block inside it is unwrapped."""
    text = text or ""
    reasoning = ""
    if "</think>" in text:
        head, _, text = text.rpartition("</think>")
        reasoning = head.replace("<think>", "").strip()
    m = re.search(r"<answer>(.*?)(</answer>|$)", text, re.S)
    if m:
        text = m.group(1)
    return reasoning, text.strip()


def first_json_value(text: str) -> Any:
    """First complete JSON value starting at a ``[`` or ``{`` (official parsing rule)."""
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch in "[{":
            try:
                value, _ = decoder.raw_decode(text, i)
                return value
            except ValueError:
                continue
    raise ValueError("no JSON value in the answer")


def _items(value: Any) -> list | None:
    """The list of box items in a JSON answer, or None when the shape is unknown."""
    if isinstance(value, list):
        if len(value) == 4 and all(isinstance(v, (int, float)) for v in value):
            return [{"bbox_2d": value}]
        return value
    if isinstance(value, dict):
        if any(k in value for k in BOX_KEYS):
            return [value]
        for key in LIST_KEYS:
            if isinstance(value.get(key), list):
                return value[key]
    return None


def _to_box(item: Any, target: str, width: int, height: int) -> GroundedBox:
    if not isinstance(item, dict):
        return GroundedBox(target, None, None, None, False, "item is not an object")
    coords = next((item[k] for k in BOX_KEYS if k in item), None)
    raw_label = next((str(item[k]) for k in LABEL_KEYS if k in item and item[k] is not None), None)
    if coords is None and all(k in item for k in ("x1", "y1", "x2", "y2")):
        coords = [item["x1"], item["y1"], item["x2"], item["y2"]]
    if not (isinstance(coords, list) and len(coords) == 4
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in coords)):
        return GroundedBox(target, raw_label, None, None, False, "no [x1, y1, x2, y2] numbers")
    x1, y1, x2, y2 = (float(v) for v in coords)
    norm = [x1, y1, x2, y2]
    if not all(0.0 <= v <= 1000.0 for v in norm):
        # Probably pixels or another scale: not converted, not guessed.
        return GroundedBox(target, raw_label, norm, None, False, "coordinates outside 0..1000")
    if not (x1 < x2 and y1 < y2):
        return GroundedBox(target, raw_label, norm, None, False, "not x1 < x2 and y1 < y2")
    px = [x1 / 1000.0 * width, y1 / 1000.0 * height, x2 / 1000.0 * width, y2 / 1000.0 * height]
    return GroundedBox(target, raw_label, norm, [round(v, 2) for v in px], True)


def parse_grounding(answer: str, target: str, width: int, height: int) -> GroundingParse:
    """Classify and parse the answer text (reasoning already removed)."""
    try:
        value = first_json_value(answer)
    except ValueError:
        if _ABSENT.search(answer):
            return GroundingParse("absent_answer", detail="no JSON; text states absence (heuristic)")
        if _UNABLE.search(answer):
            return GroundingParse("unable", detail="no JSON; text states it cannot tell (heuristic)")
        return GroundingParse("parse_error", detail="no JSON value in the answer")
    items = _items(value)
    if items is None:
        return GroundingParse("parse_error", detail="JSON of an unexpected shape", json_value=value)
    if not items:
        return GroundingParse("none_detected", detail="empty list", json_value=value)
    boxes = [_to_box(item, target, width, height) for item in items]
    n_valid = sum(b.valid for b in boxes)
    if n_valid == 0:
        return GroundingParse("parse_error", boxes, detail=f"{len(boxes)} item(s), none valid", json_value=value)
    detail = f"{n_valid} valid box(es)" + (f", {len(boxes) - n_valid} invalid" if n_valid < len(boxes) else "")
    return GroundingParse("detected", boxes, detail=detail, json_value=value)
