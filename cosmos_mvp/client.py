"""HTTP client for the Cosmos3 Reasoner NIM (OpenAI-compatible), stdlib only.

Every call is independent: one user message holding one image and one prompt, no
conversation history, so the real and the generated image never see each other.
The endpoint is configurable (COSMOS_NIM_URL), which keeps a later split into a CPU
host for the app and a GPU host for the NIM possible.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field

from .config import InferenceParams
from .images import ImageInput

#: Error kinds recorded in results (never a model answer).
ERROR_KINDS = ("connection", "timeout", "http", "invalid_json", "no_choices")


@dataclass
class ChatResponse:
    ok: bool
    elapsed_s: float
    status: int | None = None
    content: str | None = None          # choices[0].message.content
    reasoning_content: str | None = None
    finish_reason: str | None = None
    usage: dict | None = None
    model: str | None = None
    body: dict | str | None = None      # raw response (JSON, or text when not JSON)
    error: dict | None = None           # {"kind", "status", "message"}
    request: dict = field(default_factory=dict)  # the request with the image replaced by its hash

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class BackendInfo:
    """What answered: recorded in every manifest, shown in the UI header."""

    url: str
    reachable: bool
    ready: bool
    fake: bool
    model: str | None
    metadata: dict | None
    profile: dict | None      # selected profile id + tags, and the size / SHA-256 of /v1/manifest
    version: dict | None
    models: dict | None
    error: str | None = None

    @property
    def label(self) -> str:
        if not self.reachable:
            return "NIM unreachable"
        kind = "FAKE NIM (no model, test responses)" if self.fake else "Cosmos3 Reasoner NIM"
        return f"{kind}: {self.model or 'model unknown'}{'' if self.ready else ' (not ready)'}"

    def to_dict(self) -> dict:
        return asdict(self)


class NimClient:
    def __init__(self, base_url: str, timeout_s: float = 600.0):
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        # Never through a proxy: the NIM is on the host / compose network, and images
        # must not leave it.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._model: str | None = None
        self._profile_cache: tuple[tuple, dict] | None = None

    # ------------------------------------------------------------- plumbing
    def _request(self, method: str, path: str, payload: dict | None, timeout: float):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.base_url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "Accept": "application/json"})
        t0 = time.perf_counter()
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
                status = resp.status
        except urllib.error.HTTPError as exc:
            raw = exc.read() if exc.fp else b""
            return exc.code, raw, time.perf_counter() - t0, None
        except TimeoutError as exc:
            return None, b"", time.perf_counter() - t0, ("timeout", str(exc) or "timed out")
        except urllib.error.URLError as exc:
            kind = "timeout" if isinstance(exc.reason, TimeoutError) else "connection"
            return None, b"", time.perf_counter() - t0, (kind, str(exc.reason))
        except OSError as exc:
            return None, b"", time.perf_counter() - t0, ("connection", str(exc))
        return status, raw, time.perf_counter() - t0, None

    def get_json(self, path: str, timeout: float = 10.0) -> tuple[int | None, dict | None, str | None]:
        status, raw, _, err = self._request("GET", path, None, timeout)
        if err:
            return None, None, f"{err[0]}: {err[1]}"
        try:
            return status, json.loads(raw.decode("utf-8")), None
        except (ValueError, UnicodeDecodeError):
            return status, None, f"non-JSON response (HTTP {status})"

    # ------------------------------------------------------------- service
    def ready(self) -> bool:
        status, _, err = self.get_json("/v1/health/ready", timeout=5)
        return err is None and status == 200

    def describe(self) -> BackendInfo:
        status, models, err = self.get_json("/v1/models")
        if err and status is None:
            return BackendInfo(self.base_url, False, False, False, None, None, None, None, None, error=err)
        _, metadata, _ = self.get_json("/v1/metadata")
        _, version, _ = self.get_json("/v1/version")
        profile = self.profile(metadata, version)
        model = None
        try:
            model = models["data"][0]["id"]  # type: ignore[index]
        except (TypeError, KeyError, IndexError):
            pass
        fake = bool(isinstance(metadata, dict) and metadata.get("fake") is True) or "FAKE" in (model or "")
        self._model = model
        return BackendInfo(self.base_url, True, self.ready(), fake, model, metadata, profile, version, models)

    def profile(self, metadata: dict | None, version: dict | None) -> dict:
        """The selected profile from /v1/manifest, fetched once per NIM start.

        /v1/manifest lists every profile of the image (9.2 MB for cosmos3:2.2.0), so only
        the selected profile's tags plus the size and SHA-256 of the full document are kept
        (recording it whole made every manifest.json 9 MB and the UI slow; 2026-12-12)."""
        selected = (metadata or {}).get("selectedModelProfileId")
        key = (selected, json.dumps(version, sort_keys=True))
        if self._profile_cache and self._profile_cache[0] == key:
            return self._profile_cache[1]
        status, raw, _, err = self._request("GET", "/v1/manifest", None, 60)
        info: dict = {"selected_profile_id": selected}
        if err or status != 200:
            info["error"] = f"/v1/manifest: {err[1] if err else f'HTTP {status}'}"
        else:
            info.update(manifest_bytes=len(raw), manifest_sha256=hashlib.sha256(raw).hexdigest())
            try:
                import yaml   # PyYAML: an app dependency (presets)
                doc = yaml.safe_load(json.loads(raw)["manifest_file"])
                info["release"] = doc.get("release")
                info["selected_profile_tags"] = next(p["tags"] for p in doc["profiles"] if p["id"] == selected)
            except Exception as exc:  # noqa: BLE001 - recorded, not fatal
                info["error"] = f"selected profile not found in /v1/manifest: {type(exc).__name__}"
        self._profile_cache = (key, info)
        return info

    def model(self) -> str | None:
        if self._model is None:
            self.describe()
        return self._model

    # ------------------------------------------------------------- inference
    def chat(self, image: ImageInput, prompt: str, params: InferenceParams,
             response_format: dict | None = None, extra: dict | None = None) -> ChatResponse:
        """One independent request: [image, text] in a single user message.

        ``extra``: additional top-level request fields (OpenAI ``extra_body``), e.g.
        ``mm_processor_kwargs`` in the MVP2.1 resolution experiments."""
        fields = params.request_fields()
        if extra:
            fields = {**fields, **extra}
        model = self.model() or ""
        body = {
            "model": model,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": image.data_url()}},
                    {"type": "text", "text": prompt},
                ],
            }],
            **fields,
        }
        if response_format:
            body["response_format"] = response_format
        recorded = json.loads(json.dumps(body))
        recorded["messages"][0]["content"][0]["image_url"]["url"] = (
            f"<{image.mime} data URL omitted; sha256={image.sha256}; {len(image.data)} bytes>")

        status, raw, elapsed, err = self._request("POST", "/v1/chat/completions", body, self.timeout_s)
        resp = ChatResponse(ok=False, elapsed_s=round(elapsed, 3), status=status, request=recorded)
        if err:
            resp.error = {"kind": err[0], "status": None, "message": err[1]}
            return resp
        text = raw.decode("utf-8", errors="replace")
        try:
            parsed = json.loads(text)
        except ValueError:
            resp.body = text[:20000]
            resp.error = {"kind": "http" if status != 200 else "invalid_json", "status": status,
                          "message": f"non-JSON response (HTTP {status})"}
            return resp
        resp.body = parsed
        if status != 200:
            detail = parsed.get("detail") or parsed.get("error") or parsed.get("message") if isinstance(parsed, dict) else None
            resp.error = {"kind": "http", "status": status, "message": json.dumps(detail)[:2000] if detail else f"HTTP {status}"}
            return resp
        try:
            choice = parsed["choices"][0]
            message = choice.get("message") or {}
            resp.content = message.get("content")
            resp.reasoning_content = message.get("reasoning_content") or message.get("reasoning")
            resp.finish_reason = choice.get("finish_reason")
        except (KeyError, IndexError, TypeError):
            resp.error = {"kind": "no_choices", "status": status, "message": "response has no choices[0].message"}
            return resp
        resp.usage = parsed.get("usage")
        resp.model = parsed.get("model")
        resp.ok = True
        return resp
