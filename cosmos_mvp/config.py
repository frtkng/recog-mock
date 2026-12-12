"""MVP2 settings and inference parameters (pure Python, stdlib only)."""

from __future__ import annotations

import os
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Mapping

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent
DEFAULT_PRESETS_DIR = PACKAGE_DIR / "presets"

#: Grounding request modes.
#:   prompt              the JSON format is asked for in the prompt only (official notebook default)
#:   schema              guided decoding with the official ``grounding_boxes`` schema;
#:                       note its ``minItems: 1`` -- the model cannot answer "none"
#:   schema_allow_empty  the same schema with ``minItems: 0`` (our variant)
GROUNDING_MODES = ("prompt", "schema", "schema_allow_empty")


@dataclass(frozen=True)
class InferenceParams:
    """Sampling settings sent with every request.

    Defaults are the values of the official NIM cookbook
    (cosmos-framework ``.agents/skills/cookbooks/cosmos3/nim/examples/reasoner_cases.yaml``):
    max_tokens 4096, temperature 0.7, top_p 0.8, presence_penalty 0, top_k 20,
    repetition_penalty 1.0, seed 0, native thinking off (budget 512 when on).
    A fixed seed does not guarantee identical outputs; repeat runs to measure it.
    """

    max_tokens: int = 4096
    temperature: float = 0.7
    top_p: float = 0.8
    top_k: int = 20
    presence_penalty: float = 0.0
    repetition_penalty: float = 1.0
    seed: int | None = 0
    enable_thinking: bool = False
    thinking_token_budget: int = 512

    def validate(self) -> None:
        """Ranges documented for the Cosmos3 Reasoner NIM (reasoning.html)."""
        if self.max_tokens < 1:
            raise ValueError("max_tokens must be >= 1")
        if not 0.0 <= self.temperature <= 2.0:
            raise ValueError("temperature must be in [0, 2]")
        if not 0.0 < self.top_p <= 1.0:
            raise ValueError("top_p must be in (0, 1]")
        if self.top_k != -1 and self.top_k < 1:
            raise ValueError("top_k must be -1 or >= 1")
        if self.enable_thinking and self.thinking_token_budget < 1:
            raise ValueError("thinking_token_budget must be >= 1")

    def request_fields(self) -> dict:
        """Fields merged into the /v1/chat/completions body (OpenAI extra_body flattened)."""
        self.validate()
        body: dict = {
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "top_p": self.top_p,
            "presence_penalty": self.presence_penalty,
            "top_k": self.top_k,
            "repetition_penalty": self.repetition_penalty,
            "chat_template_kwargs": {"enable_thinking": self.enable_thinking},
        }
        if self.seed is not None:
            body["seed"] = self.seed
        if self.enable_thinking:
            body["thinking_token_budget"] = self.thinking_token_budget
        return body

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping) -> "InferenceParams":
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        return cls(**known)


def git_commit() -> str:
    """App commit: baked into the image (RECOG_GIT_COMMIT) or read from the checkout.

    A checkout with uncommitted changes is reported with a ``-dirty`` suffix so a
    manifest never claims a commit it does not match.
    """
    env = os.environ.get("RECOG_GIT_COMMIT", "").strip()
    if env:
        return env
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True,
                             text=True, check=True, timeout=5).stdout.strip()
        # Untracked files count too (a new module would run without being committed).
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "cosmos_mvp", "app"], cwd=REPO_ROOT,
                               capture_output=True, text=True, check=True, timeout=5).stdout.strip()
        return sha + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001 - no git in the environment
        return "unknown"


@dataclass(frozen=True)
class Settings:
    nim_url: str = "http://127.0.0.1:8000"
    request_timeout_s: float = 600.0
    output_dir: Path = REPO_ROOT / "outputs" / "mvp2"
    presets_dir: Path = DEFAULT_PRESETS_DIR
    nim_image: str = ""
    nim_image_digest: str = ""
    host_gpu: str = ""
    scheduled_stop: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        base = cls()
        return cls(
            nim_url=env.get("COSMOS_NIM_URL", base.nim_url).rstrip("/"),
            request_timeout_s=float(env.get("COSMOS_REQUEST_TIMEOUT_S", base.request_timeout_s)),
            output_dir=Path(env.get("COSMOS_OUTPUT_DIR", base.output_dir)),
            presets_dir=Path(env.get("COSMOS_PRESETS_DIR", base.presets_dir)),
            nim_image=env.get("COSMOS_NIM_IMAGE", ""),
            nim_image_digest=env.get("COSMOS_NIM_IMAGE_DIGEST", ""),
            host_gpu=env.get("COSMOS_HOST_GPU", ""),
            scheduled_stop=env.get("RECOG_SCHEDULED_STOP", ""),
        )
