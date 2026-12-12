"""Evaluate one image or a real/generated pair (UI-independent; used by the UI, the CLI
and the tests).

Each image is evaluated on its own: every grounding target and every question is a
separate request with the same model, prompt and parameters, and no request carries
the other image or any earlier answer.
"""

from __future__ import annotations

import platform
import secrets
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from . import __version__
from .client import BackendInfo, NimClient
from .compare import compare_target, summarize
from .config import GROUNDING_MODES, InferenceParams, Settings, git_commit
from .grounding import DEFAULT_TEMPLATE, build_prompt, parse_grounding, response_format, split_reasoning
from .images import ImageInput
from .vqa import Question

RUN_SCHEMA = "recog-mock/mvp2-run/1"

#: Shown in the UI and stored in every manifest (MVP1 rule: state the assumptions).
ASSUMPTIONS = [
    "Each image is evaluated independently with the same model, prompts and parameters; "
    "no request contains the other image or any earlier answer.",
    "Grounding boxes are returned normalized to 0..1000 (origin top-left) and converted to "
    "pixels of the original image; boxes outside 0..1000 are not converted.",
    "Images are taken in their EXIF display orientation (the NIM was observed to apply it); box "
    "coordinates and sizes refer to the displayed image. The bytes are sent unchanged.",
    "The model returns no confidence score; none is shown or invented.",
    "absent_answer / unable are keyword heuristics on answers without JSON.",
    "A real/generated pair is assumed to show the same scene, camera and moment (not verified). "
    "IoU and centre offsets are computed only for identical resolutions (generated minus real).",
    "VQA answers are compared by people; nothing is scored. Distances are model estimates, not measurements.",
    "A fixed seed does not guarantee identical outputs; use repeats to see the variation.",
]

Progress = Callable[[int, int, str], None]


@dataclass
class EvalRequest:
    targets: list[str]
    questions: list[Question]
    params: InferenceParams = field(default_factory=InferenceParams)
    grounding_mode: str = "prompt"
    grounding_template: str = DEFAULT_TEMPLATE
    repeat: int = 1

    def validate(self) -> None:
        self.params.validate()
        if self.grounding_mode not in GROUNDING_MODES:
            raise ValueError(f"grounding_mode must be one of {GROUNDING_MODES}")
        if not 1 <= self.repeat <= 20:
            raise ValueError("repeat must be 1..20")
        if not self.targets and not self.questions:
            raise ValueError("give at least one grounding target or one question")
        for t in self.targets:
            build_prompt(t, self.grounding_template)  # raises on an empty target / bad template

    def to_dict(self) -> dict:
        return {"targets": list(self.targets), "questions": [q.to_dict() for q in self.questions],
                "params": self.params.to_dict(), "grounding_mode": self.grounding_mode,
                "grounding_template": self.grounding_template, "repeat": self.repeat}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def ground(client: NimClient, image: ImageInput, target: str, req: EvalRequest) -> dict:
    prompt = build_prompt(target, req.grounding_template)
    resp = client.chat(image, prompt, req.params, response_format(req.grounding_mode))
    item = {"kind": "grounding", "target": target.strip(), "prompt": prompt, "elapsed_s": resp.elapsed_s,
            "finish_reason": resp.finish_reason, "boxes": [], "answer": None, "reasoning": None}
    if not resp.ok:
        item.update(status="api_error", detail=f"{resp.error['kind']}: {resp.error['message']}")
    else:
        reasoning, answer = split_reasoning(resp.content)
        parsed = parse_grounding(answer, target.strip(), image.width, image.height)
        item.update(status=parsed.status, detail=parsed.detail, answer=answer,
                    reasoning=resp.reasoning_content or reasoning or None,
                    boxes=[b.__dict__ for b in parsed.boxes])
        if resp.finish_reason == "length":
            # Observed on AWS: a repetitive box list ran into max_tokens and the first complete
            # object was parsed as "1 box". An incomplete answer is never counted.
            item.update(status="truncated", detail=f"output hit max_tokens; parsed so far: {parsed.status}, {parsed.detail}")
    item["response"] = resp.to_dict()
    return item


def ask(client: NimClient, image: ImageInput, question: Question, req: EvalRequest) -> dict:
    prompt = question.prompt()
    resp = client.chat(image, prompt, req.params)
    item = {"kind": "vqa", "question_id": question.id, "question": question.text, "category_id": question.category_id,
            "prompt": prompt, "elapsed_s": resp.elapsed_s, "finish_reason": resp.finish_reason,
            "answer": None, "reasoning": None}
    if not resp.ok:
        item.update(status="api_error", detail=f"{resp.error['kind']}: {resp.error['message']}")
    else:
        reasoning, answer = split_reasoning(resp.content)
        status = "answered" if answer else "empty"
        if resp.finish_reason == "length":
            status = "truncated"
        item.update(status=status, detail="", answer=answer, reasoning=resp.reasoning_content or reasoning or None)
    item["response"] = resp.to_dict()
    return item


def evaluate_image(client: NimClient, image: ImageInput, req: EvalRequest, role: str,
                   progress: Progress | None = None, done: int = 0, total: int = 0) -> dict:
    t0 = time.perf_counter()
    grounding, vqa = [], []
    for r in range(req.repeat):
        for t in req.targets:
            if progress:
                progress(done, total, f"{role}: grounding '{t}' (run {r + 1})")
            grounding.append({**ground(client, image, t, req), "repeat": r})
            done += 1
        for q in req.questions:
            if progress:
                progress(done, total, f"{role}: {q.id or 'question'} (run {r + 1})")
            vqa.append({**ask(client, image, q, req), "repeat": r})
            done += 1
    return {"role": role, "grounding": grounding, "vqa": vqa, "elapsed_s": round(time.perf_counter() - t0, 3)}


def _pixel_boxes(item: dict) -> list:
    return [b["bbox_px"] for b in item["boxes"] if b["valid"]]


def compare_results(real: dict, gen: dict, real_img: ImageInput, gen_img: ImageInput, req: EvalRequest) -> dict:
    per_repeat = []
    for r in range(req.repeat):
        rg = {g["target"]: g for g in real["grounding"] if g["repeat"] == r}
        gg = {g["target"]: g for g in gen["grounding"] if g["repeat"] == r}
        comps = [compare_target(t, rg[t]["status"], _pixel_boxes(rg[t]), gg[t]["status"], _pixel_boxes(gg[t]),
                                real_img.size, gen_img.size)
                 for t in (x.strip() for x in req.targets)]
        per_repeat.append({"repeat": r, "targets": [c.to_dict() for c in comps], "summary": summarize(comps)})
    return {"same_resolution": real_img.size == gen_img.size,
            "real_size": list(real_img.size), "gen_size": list(gen_img.size), "per_repeat": per_repeat}


def evaluate(client: NimClient, images: dict[str, ImageInput], req: EvalRequest, backend: BackendInfo,
             settings: Settings, metadata: dict[str, dict] | None = None, progress: Progress | None = None) -> dict:
    """``images``: {"single": img} or {"real": img, "generated": img}."""
    req.validate()
    roles = list(images)
    if roles not in (["single"], ["real", "generated"]):
        raise ValueError("images must be {'single'} or {'real', 'generated'} (in that order)")
    metadata = metadata or {}
    per_image = len(req.targets) + len(req.questions)
    total = per_image * req.repeat * len(roles)
    run = {
        "schema": RUN_SCHEMA,
        "run_id": new_run_id(),
        "created_at": _now(),
        "mode": "pair" if len(roles) == 2 else "single",
        "source": "inference",
        "backend": backend.to_dict(),
        "backend_label": backend.label,
        "fake": backend.fake,
        "request": req.to_dict(),
        "images": {role: {**img.describe(), "metadata": metadata.get(role, {})} for role, img in images.items()},
        "assumptions": ASSUMPTIONS,
        "app": {"name": "recog-mock MVP2", "version": __version__, "git_commit": git_commit()},
        "environment": {"python": sys.version.split()[0], "platform": platform.platform(),
                        "nim_url": settings.nim_url, "nim_image": settings.nim_image,
                        "nim_image_digest": settings.nim_image_digest, "host_gpu": settings.host_gpu},
        "results": {},
    }
    t0 = time.perf_counter()
    done = 0
    for role, img in images.items():
        run["results"][role] = evaluate_image(client, img, req, role, progress, done, total)
        done += per_image * req.repeat
    if run["mode"] == "pair":
        run["comparison"] = compare_results(run["results"]["real"], run["results"]["generated"],
                                            images["real"], images["generated"], req)
    run["elapsed_s"] = round(time.perf_counter() - t0, 3)
    run["finished_at"] = _now()
    if progress:
        progress(total, total, "done")
    return run
