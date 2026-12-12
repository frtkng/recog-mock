"""VQA question presets (YAML files) and prompt assembly.

Presets live in ``cosmos_mvp/presets/*.yaml`` (or COSMOS_PRESETS_DIR). Adding a
category or a question is a file edit; no code change. Answers are shown to people
side by side; nothing here scores them.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml


class PresetError(ValueError):
    """A preset file is malformed."""


@dataclass(frozen=True)
class Question:
    id: str | None          # None for a free-form question
    text: str
    category_id: str | None = None
    instruction: str = ""   # common + category instruction appended to the question

    def prompt(self) -> str:
        return self.text.strip() + (f"\n\n{self.instruction.strip()}" if self.instruction.strip() else "")

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Category:
    id: str
    title: str
    instruction: str
    questions: list[Question] = field(default_factory=list)


@dataclass
class PresetCatalog:
    common_instruction: str
    categories: list[Category]
    sources: list[str]

    def category(self, cid: str) -> Category:
        for c in self.categories:
            if c.id == cid:
                return c
        raise KeyError(cid)

    def question(self, qid: str) -> Question:
        for c in self.categories:
            for q in c.questions:
                if q.id == qid:
                    return q
        raise KeyError(qid)

    def by_text(self, text: str) -> Question | None:
        """The preset whose question text matches (after strip), so an unedited preset
        keeps its id and instruction; an edited one becomes free-form."""
        for c in self.categories:
            for q in c.questions:
                if q.text.strip() == text.strip():
                    return q
        return None

    def free_form(self, text: str) -> Question:
        """A free-form question still gets the common instruction (no guessing)."""
        return Question(None, text.strip(), None, self.common_instruction)

    def resolve(self, text: str) -> Question:
        return self.by_text(text) or self.free_form(text)


def _join(*parts: str) -> str:
    return "\n".join(p.strip() for p in parts if p and p.strip())


def load_presets(path: str | Path) -> PresetCatalog:
    """Load one YAML file or every ``*.yaml`` in a directory (name order)."""
    path = Path(path)
    files = sorted(path.glob("*.yaml")) if path.is_dir() else [path]
    if not files:
        raise PresetError(f"no preset files in {path}")
    common = ""
    categories: list[Category] = []
    seen_q: set[str] = set()
    seen_c: set[str] = set()
    for f in files:
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise PresetError(f"{f.name}: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("categories", []), list):
            raise PresetError(f"{f.name}: expected a mapping with a 'categories' list")
        if data.get("common_instruction"):
            if common and data["common_instruction"].strip() != common:
                raise PresetError(f"{f.name}: a different common_instruction is already defined")
            common = data["common_instruction"].strip()
        for c in data.get("categories", []):
            if not isinstance(c, dict) or not c.get("id") or not isinstance(c.get("questions"), list):
                raise PresetError(f"{f.name}: every category needs an id and a questions list")
            if c["id"] in seen_c:
                raise PresetError(f"{f.name}: duplicate category id {c['id']}")
            seen_c.add(c["id"])
            categories.append(Category(c["id"], c.get("title") or c["id"], (c.get("instruction") or "").strip(),
                                       [Question(q.get("id"), q.get("text", ""), c["id"], "")  # filled below
                                        for q in c["questions"]]))
            for q in categories[-1].questions:
                if not q.id or not q.text.strip():
                    raise PresetError(f"{f.name}: every question needs an id and a text")
                if q.id in seen_q:
                    raise PresetError(f"{f.name}: duplicate question id {q.id}")
                seen_q.add(q.id)
    for c in categories:
        c.questions = [Question(q.id, q.text.strip(), c.id, _join(common, c.instruction)) for q in c.questions]
    return PresetCatalog(common, categories, [str(f) for f in files])
