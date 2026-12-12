"""Normalise free-text and structured answers to comparable values.

Different wording with the same meaning must not count as disagreement, so every
answer is reduced to a value of its answer type before comparing repeats or checking
ground truth. ``unable`` (not visible / uncertain / cannot tell) is a value of its own,
never silently dropped and never counted as a negative.
"""

from __future__ import annotations

import json
import re

from ..grounding import first_json_value, split_reasoning

UNABLE_VALUES = ("not visible", "uncertain")
_UNABLE_RE = re.compile(r"\b(not visible|not clearly visible|uncertain|cannot (be )?determine[d]?|can't determine|"
                        r"unable to (determine|tell|see)|cannot tell|not (be )?determinable|unclear|unknown|unreadable|illegible)\b",
                        re.I)
COLOURS = ("white", "yellow", "green", "red", "blue", "orange", "amber", "black", "gray", "grey")
COLOUR_ALIASES = {"amber": "yellow", "grey": "gray"}
NUMBER_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty".split())}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _unable(text: str) -> str | None:
    m = _UNABLE_RE.search(text)
    if not m:
        return None
    word = m.group(0).lower()
    return "not visible" if "visible" in word else "uncertain"


def _choice(text: str, choices: list[str]) -> str | None:
    """The choice mentioned first. Longer choices are matched first and their spans are
    reserved, so 'not visible' is never also read as 'visible'."""
    low = _clean(text)
    taken: list[tuple[int, int]] = []
    hits: list[tuple[int, str]] = []
    for c in sorted(choices, key=len, reverse=True):
        for m in re.finditer(r"(?<![a-z])" + re.escape(c.lower()) + r"(?![a-z])", low):
            if any(s0 <= m.start() and m.end() <= e0 for s0, e0 in taken):
                continue
            hits.append((m.start(), c))
            taken.append((m.start(), m.end()))
    return min(hits)[1] if hits else None


def _yes_no(text: str) -> str | None:
    low = _clean(text)
    if re.match(r"^(yes|yeah|correct)\b", low):
        return "yes"
    if re.match(r"^no\b", low):
        return "no"
    un = _unable(low)
    if re.search(r"\b(there (is|are) no|no \w+ (is|are) (visible|present)|does not|doesn't|not present|none)\b", low):
        return "no"
    if un:
        return un
    if re.search(r"\b(there (is|are)|is visible|are visible|is present|appears?)\b", low):
        return "yes"
    return None


def _colour(text: str) -> str | None:
    low = _clean(text)
    found = [(m.start(), m.group(1)) for m in re.finditer(r"\b(" + "|".join(COLOURS) + r")\b", low)]
    un = _unable(low)
    if found:
        c = sorted(found)[0][1]
        return COLOUR_ALIASES.get(c, c)
    return un


def _number(text: str) -> int | str | None:
    low = _clean(text)
    m = re.search(r"(?<![\d.])(\d+)(?![\d.])", low)
    if m:
        return int(m.group(1))
    for w, n in NUMBER_WORDS.items():
        if re.search(rf"\b{w}\b", low):
            return n
    return _unable(low)


NORMALISERS = {"yes_no": _yes_no, "colour": _colour, "number": _number, "count": _number}


def normalise(answer: str | None, spec: dict | None) -> dict:
    """{value, kind: ok | unable | parse_error | free, json} for an answer and its answer spec.

    spec: {"type": choice | yes_no | colour | number | count | json | free,
           "choices": [...], "field": "...", "subtype": ...}
    """
    spec = spec or {"type": "free"}
    _, text = split_reasoning(answer or "")
    kind_of = spec.get("type", "free")
    if kind_of == "free":
        return {"value": _clean(text), "kind": "free"}
    data = None
    if kind_of == "json":
        try:
            data = first_json_value(text)
        except ValueError:
            return {"value": None, "kind": "parse_error"}
        value = data.get(spec["field"]) if isinstance(data, dict) else None
        if value is None:
            return {"value": None, "kind": "parse_error", "json": data}
        sub = {**spec, "type": spec.get("subtype", "free")}
        out = normalise(json.dumps(value) if not isinstance(value, str) else value, sub)
        out["json"] = data
        return out
    low = _clean(text)
    for alias, target in (spec.get("aliases") or {}).items():
        if alias.lower() in low:
            low = low.replace(alias.lower(), target.lower())
    text = low
    if kind_of == "choice":
        value = _choice(text, spec["choices"])
    elif kind_of in ("number", "count") and spec.get("choices"):
        # a number, or one of the non-numeric options ("none", "not visible", "uncertain")
        value = _number(text)
        named = _choice(text, spec["choices"])
        if named is not None and not isinstance(value, int):
            value = named
    else:
        value = NORMALISERS[kind_of](text)
    if value is None:
        return {"value": None, "kind": "parse_error"}
    if value in UNABLE_VALUES and value not in (spec.get("choices") or ()):
        return {"value": value, "kind": "unable"}
    if isinstance(value, str) and value in UNABLE_VALUES:
        return {"value": value, "kind": "unable"}
    return {"value": value, "kind": "ok"}
