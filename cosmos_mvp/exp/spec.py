"""Experiment, prompt, dataset and ground-truth files -> trials with stable ids.

Files (YAML, cosmos_mvp/exp/configs/mvp2.1/):
  dataset.yaml   image id -> file in the sample directory, SHA-256, source, license
  prompts.yaml   instructions, JSON schemas, grounding templates and the prompts
                 (each with an answer spec for normalisation and an optional ground-truth key)
  gt.yaml        ground truth per image; only status "confirmed" (a person checked it) or
                 "public" (a published annotation) is ever scored; "candidate" (Claude's
                 visual reading) never is
  <exp>.yaml     one experiment: cases (image x prompts), variants, conditions (one
                 factor at a time), repeats, request order

A trial is (experiment, image, variant, prompt, condition, repeat); its id is a hash of
those, so a resumed run skips exactly the trials already done.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..config import InferenceParams
from ..grounding import response_format as grounding_response_format

CONFIG_DIR = Path(__file__).resolve().parent / "configs" / "mvp2.1"
SCORABLE = ("confirmed", "public")


def load_yaml(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


@dataclass
class Prompt:
    id: str
    kind: str                       # vqa | grounding
    text: str = ""                  # vqa question (or the full prompt when instruction is empty)
    target: str = ""                # grounding target
    template: str = ""              # grounding template with {target}
    instruction: str = ""
    answer: dict = field(default_factory=lambda: {"type": "free"})
    response_format: dict | None = None
    response_format_name: str | None = None
    gt: str | None = None           # ground-truth key, e.g. "lane.left.color"
    format: str = ""                # label of the prompt format (B1 free, B2 choice, ...)

    def render(self) -> str:
        if self.kind == "grounding":
            if "{target}" not in self.template:
                raise ValueError(f"{self.id}: grounding template needs {{target}}")
            return self.template.replace("{target}", self.target)
        return self.text.strip() + (f"\n\n{self.instruction.strip()}" if self.instruction.strip() else "")


def _choice_text(q: dict) -> str:
    if q.get("type") == "number":
        return ("Answer with the number only. " + " ".join(f'Answer "{c}" {why}.' for c, why in q.get("choice_notes", {}).items()))
    return "Choose exactly one of: " + ", ".join(q["choices"]) + ". Answer with that option only."


def _json_text(q: dict) -> str:
    allowed = "a number" if q.get("type") == "number" else "one of " + ", ".join(f'"{c}"' for c in q["choices"])
    extra = (" or one of " + ", ".join(f'"{c}"' for c in q.get("choices", []))) if q.get("type") == "number" else ""
    return ('Return only a JSON object with the keys "visible" (true or false: is the thing asked about visible), '
            f'"answer" ({allowed}{extra}) and "evidence" (a short description of what in the image supports the answer).')


def _json_schema(q: dict) -> dict:
    answer = ({"type": "string"} if q.get("type") == "number" else {"type": "string", "enum": q["choices"]})
    return {"type": "object", "properties": {"visible": {"type": "boolean"}, "answer": answer,
                                             "evidence": {"type": "string"}},
            "required": ["visible", "answer", "evidence"], "additionalProperties": False}


def _expand_questions(data: dict, instr: dict) -> list[Prompt]:
    """questions x formats -> prompts '<question>.<format>' (B1 free ... B4 evidence)."""
    out = []
    for q in data.get("questions", []):
        for fmt, f in data["formats"].items():
            keys = f.get("instruction", [])
            keys = [keys] if isinstance(keys, str) else keys
            parts = [q["text"].strip()]
            if f.get("suffix") == "choice":
                ct = _choice_text(q)
                if "think" in keys:   # do not contradict the <think>/<answer> format
                    ct = ct.replace("Answer with that option only.", "Put only that option inside <answer>.")
                    ct = ct.replace("Answer with the number only.", "Put only the number inside <answer>.")
                parts.append(ct)
            elif f.get("suffix") == "json":
                parts.append(_json_text(q))
            text = " ".join(parts)
            instruction = "\n".join(instr[k].strip() for k in keys if instr.get(k))
            base_type = q.get("type", "choice")
            choice_answer = ({"type": "number", "choices": q.get("choices", []), "aliases": q.get("aliases", {})}
                             if base_type == "number" else
                             {"type": "choice", "choices": q["choices"], "aliases": q.get("aliases", {})})
            if f.get("suffix") == "json":
                answer = {"type": "json", "field": "answer", **{k: v for k, v in choice_answer.items() if k != "type"},
                          "subtype": choice_answer["type"]}
            elif f.get("suffix") == "choice":
                answer = choice_answer
            else:
                answer = {"type": base_type if base_type != "choice" else q.get("free_type", "free"),
                          "choices": q.get("choices", []), "aliases": q.get("aliases", {})}
            rf = None
            if f.get("response_format") == "question_schema":
                rf = {"type": "json_schema", "json_schema": {"name": q["id"], "schema": _json_schema(q)}}
            out.append(Prompt(id=f"{q['id']}.{fmt}", kind="vqa", text=text, instruction=instruction, answer=answer,
                              response_format=rf, response_format_name=q["id"] if rf else None, gt=q.get("gt"),
                              format=fmt))
    return out


def _expand_presets(data: dict) -> list[Prompt]:
    """MVP2 preset questions verbatim (text + MVP2 instructions) as 'mvp2.<id>'."""
    if not data.get("mvp2_presets"):
        return []
    from ..config import DEFAULT_PRESETS_DIR
    from ..vqa import load_presets as load_mvp2
    cat = load_mvp2(DEFAULT_PRESETS_DIR)
    out = []
    for qid, answer in data["mvp2_presets"].items():
        q = cat.question(qid)
        out.append(Prompt(id=f"mvp2.{qid}", kind="vqa", text=q.text, instruction=q.instruction,
                          answer=answer, gt=answer.get("gt"), format="mvp2"))
    return out


def _expand_groundings(data: dict, templates: dict) -> list[Prompt]:
    out = []
    for g in data.get("groundings", []):
        slug = g["id"]
        for t in g["templates"]:
            rf_name = None
            name = t
            if t.endswith("+schema"):
                name, rf_name = t[:-len("+schema")], "grounding_allow_empty"
            rf = grounding_response_format("schema_allow_empty") if rf_name else None
            out.append(Prompt(id=f"g.{slug}.{t.replace('+schema', 's')}", kind="grounding", target=g["target"],
                              template=templates[name], response_format=rf, response_format_name=rf_name,
                              gt=g.get("gt"), format=t))
    return out


def load_prompts(path: str | Path | None = None) -> dict[str, Prompt]:
    data = load_yaml(path or CONFIG_DIR / "prompts.yaml")
    instr = data.get("instructions", {})
    schemas = data.get("schemas", {})
    templates = data.get("templates", {})
    out: dict[str, Prompt] = {}
    for pr in _expand_questions(data, instr) + _expand_presets(data) + _expand_groundings(data, templates):
        if pr.id in out:
            raise ValueError(f"duplicate prompt id {pr.id}")
        out[pr.id] = pr
    for p in data.get("prompts", []):
        if p["id"] in out:
            raise ValueError(f"duplicate prompt id {p['id']}")
        keys = p.get("instruction", [])
        keys = [keys] if isinstance(keys, str) else keys
        instruction = "\n".join(instr[k].strip() for k in keys if instr.get(k))
        rf, rf_name = None, p.get("response_format")
        if rf_name in ("grounding_boxes", "grounding_allow_empty"):
            rf = grounding_response_format("schema" if rf_name == "grounding_boxes" else "schema_allow_empty")
        elif rf_name:
            rf = {"type": "json_schema", "json_schema": {"name": rf_name, "schema": schemas[rf_name]}}
        out[p["id"]] = Prompt(id=p["id"], kind=p["kind"], text=p.get("text", ""), target=p.get("target", ""),
                              template=templates.get(p.get("template", ""), p.get("template", "")),
                              instruction=instruction, answer=p.get("answer", {"type": "free"}),
                              response_format=rf, response_format_name=rf_name, gt=p.get("gt"),
                              format=p.get("format", ""))
    return out


def _merged(paths: list[Path]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in paths:
        for k, v in (load_yaml(p).get("images") or {}).items():
            if k in out:
                raise ValueError(f"image {k} defined twice ({p.name})")
            out[k] = v
    return out


def load_dataset(path: str | Path | None = None) -> dict[str, dict]:
    """dataset.yaml plus every *_dataset.yaml next to it (e.g. coco_dataset.yaml)."""
    if path:
        return _merged([Path(path)])
    return _merged([CONFIG_DIR / "dataset.yaml", *sorted(CONFIG_DIR.glob("*_dataset.yaml"))])


def load_gt(path: str | Path | None = None) -> dict[str, dict]:
    """gt.yaml plus every *_gt.yaml next to it (e.g. coco_gt.yaml, public annotations)."""
    if path:
        return _merged([Path(path)]) if Path(path).exists() else {}
    files = [f for f in [CONFIG_DIR / "gt.yaml", *sorted(CONFIG_DIR.glob("*_gt.yaml"))] if f.exists()]
    return _merged(files)


def scorable_gt(gt: dict, image: str, key: str | None):
    """The ground-truth value if it may be scored (confirmed or public), else None."""
    if not key:
        return None
    item = (gt.get(image) or {}).get(key)
    if isinstance(item, dict) and item.get("status") in SCORABLE:
        return item.get("value")
    return None


@dataclass
class Experiment:
    id: str
    description: str
    hypothesis: str
    cases: list[tuple[str, str]]                 # (image, prompt id)
    variants: dict[str, dict[str, list]]         # image -> variant id -> ops
    reference_variant: str
    base_params: dict
    conditions: dict[str, dict]                  # id -> {"params": {...}, "extra": {...}}
    repeats: int
    order: str
    encode: dict
    nim_config: str
    raw: dict

    def params(self, condition: str) -> tuple[InferenceParams, dict]:
        c = self.conditions[condition]
        merged = {**self.base_params, **c.get("params", {})}
        return InferenceParams.from_dict(merged), copy.deepcopy(c.get("extra") or {})


def load_experiment(path: str | Path, prompts: dict[str, Prompt], dataset: dict[str, dict]) -> Experiment:
    raw = load_yaml(path)
    cases: list[tuple[str, str]] = []
    for c in raw["cases"]:
        for pid in c["prompts"]:
            if pid not in prompts:
                raise ValueError(f"{raw['id']}: unknown prompt {pid}")
            if c["image"] not in dataset:
                raise ValueError(f"{raw['id']}: unknown image {c['image']}")
            cases.append((c["image"], pid))
    images = sorted({i for i, _ in cases}, key=[i for i, _ in cases].index)
    glob = raw.get("variants") or {"orig": []}
    per_image = raw.get("image_variants") or {}
    variants = {}
    for img in images:
        v = dict(glob)
        v.update(per_image.get(img, {}))
        if raw.get("only_image_variants"):
            v = {k: ops for k, ops in v.items() if k in per_image.get(img, {}) or k == raw.get("reference_variant", "orig")}
        variants[img] = v
    conditions = raw.get("conditions") or {"base": {}}
    return Experiment(id=raw["id"], description=raw.get("description", ""), hypothesis=raw.get("hypothesis", ""),
                      cases=cases, variants=variants, reference_variant=raw.get("reference_variant", "orig"),
                      base_params=raw.get("params", {}), conditions=conditions, repeats=int(raw.get("repeats", 1)),
                      order=raw.get("order", "blocked"), encode=raw.get("encode", {"format": "JPEG", "quality": 95}),
                      nim_config=raw.get("nim_config", "default"), raw=raw)


def trial_id(*parts) -> str:
    return hashlib.sha1(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:16]


def trials(exp: Experiment) -> list[dict]:
    """All trials in execution order.

    blocked:     the repeats of one request run back to back (same question consecutively)
    interleaved: one pass over every request, then the next repeat (other questions in between)
    """
    units = [(img, vid, pid, cid) for img, pid in exp.cases for vid in exp.variants[img] for cid in exp.conditions]
    out = []
    if exp.order == "blocked":
        seq = [(u, r) for u in units for r in range(exp.repeats)]
    elif exp.order == "interleaved":
        seq = [(u, r) for r in range(exp.repeats) for u in units]
    else:
        raise ValueError(f"order must be blocked or interleaved, got {exp.order}")
    for i, ((img, vid, pid, cid), r) in enumerate(seq):
        out.append({"id": trial_id(exp.id, img, vid, pid, cid, r), "experiment": exp.id, "image": img,
                    "variant": vid, "prompt": pid, "condition": cid, "repeat": r, "order_index": i})
    return out


def estimate_seconds(exp: Experiment, prompts: dict[str, Prompt]) -> float:
    """Rough GPU time from the MVP2 medians (grounding 1.47 s, VQA 0.21 s; x4 with thinking)."""
    total = 0.0
    for t in trials(exp):
        p = prompts[t["prompt"]]
        base = 1.47 if p.kind == "grounding" else 0.21
        params, _ = exp.params(t["condition"])
        total += base * (4 if params.enable_thinking else 1)
    return total
