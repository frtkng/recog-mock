"""Resumable experiment execution against the NIM.

Output: <out>/<experiment>/<label>/
  manifest.json   provenance (git SHA, NIM image/digest, model id, selected profile, NIM
                  configuration label, experiment/prompt/dataset definitions, sessions)
  results.jsonl   one line per request, appended and flushed immediately (survives an
                  instance stop); raw response, parsed result, timing, order, repeat
  variants/       every input image actually sent (with SHA-256 and the transform record)

Re-running the same command skips trials already done (by trial id) and retries API
errors. Nothing is ever served from a result cache: every trial is a new request,
and /v1/metrics is sampled before and after to show the requests reached the NIM.
"""

from __future__ import annotations

import json
import os
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from ..client import NimClient
from ..config import Settings, git_commit
from ..grounding import parse_grounding, split_reasoning
from ..images import load_image
from .normalize import normalise
from .spec import Experiment, Prompt, trials
from .transforms import OPS_VERSION, Variant, apply, load_upright, sha256


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def nim_request_counters(client: NimClient) -> dict:
    """Request counters from the NIM's Prometheus endpoint (proof that requests were served)."""
    status, raw, _, err = client._request("GET", "/v1/metrics", None, 10)
    if err or status != 200:
        return {"error": err[1] if err else f"HTTP {status}"}
    out = {}
    for line in raw.decode("utf-8", "replace").splitlines():
        if line.startswith("#"):
            continue
        if ("request_success" in line or "num_requests" in line or "prompt_tokens_total" in line
                or "prefix_cache" in line) and " " in line:
            name, _, value = line.rpartition(" ")
            out[name[:200]] = value
    return out


class VariantCache:
    def __init__(self, exp: Experiment, dataset: dict, sample_dir: Path, out: Path):
        self.exp, self.dataset, self.sample_dir, self.out = exp, dataset, sample_dir, out
        self.cache: dict[tuple[str, str], tuple] = {}
        (out / "variants").mkdir(parents=True, exist_ok=True)

    def get(self, image: str, vid: str):
        key = (image, vid)
        if key in self.cache:
            return self.cache[key]
        entry = self.dataset[image]
        src = self.sample_dir / entry["file"]
        data = src.read_bytes()
        if entry.get("sha256") and sha256(data) != entry["sha256"]:
            raise RuntimeError(f"{image}: {src} does not match the pinned SHA-256")
        ops = self.exp.variants[image][vid]
        if not ops:
            # Unchanged input: the original bytes as-is (as MVP2 sent them; the NIM applies EXIF).
            img = load_image(data=data, name=src.name)
            variant = Variant(load_upright(data), [])
            desc = {"ops": [], "as_is": True, "ops_version": OPS_VERSION, "size": [img.width, img.height],
                    "scale_to_original": [1.0, 1.0], "offset_to_original": [0.0, 0.0]}
            payload = data
        else:
            variant = apply(load_upright(data), ops)
            fmt = self.exp.encode.get("format", "JPEG")
            payload = variant.encode(fmt, int(self.exp.encode.get("quality", 95)))
            img = load_image(data=payload, name=f"{image}__{vid}.{'png' if fmt.upper() == 'PNG' else 'jpg'}")
            desc = variant.describe()
        desc.update(image=image, variant=vid, sha256=img.sha256, bytes=len(payload), source_sha256=sha256(data))
        path = self.out / "variants" / img.name
        if not path.exists():
            path.write_bytes(payload)
        self.cache[key] = (img, variant, desc)
        return self.cache[key]


def run(exp: Experiment, prompts: dict[str, Prompt], dataset: dict, sample_dir: str | Path, settings: Settings,
        out_root: str | Path, label: str, *, max_requests: int | None = None, allow_fake: bool = False,
        stop_error_rate: float = 0.25, log=print) -> Path:
    out = Path(out_root) / exp.id / label
    out.mkdir(parents=True, exist_ok=True)
    results_path = out / "results.jsonl"
    done: set[str] = set()
    if results_path.exists():
        for line in results_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("status") != "api_error":
                    done.add(r["id"])

    client = NimClient(settings.nim_url, settings.request_timeout_s)
    backend = client.describe()
    if not (backend.reachable and backend.ready):
        raise RuntimeError(f"NIM not ready at {settings.nim_url}: {backend.error}")
    if backend.fake and not allow_fake:
        raise RuntimeError("the backend is the FAKE NIM; pass allow_fake only for tests")

    plan = trials(exp)
    session = {"started_at": _now(), "label": label, "planned": len(plan), "already_done": len(done),
               "nim_config": os.environ.get("COSMOS_NIM_CONFIG", exp.nim_config),
               "metrics_before": nim_request_counters(client)}
    manifest_path = out / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = {"schema": "recog-mock/mvp2.1-experiment/1", "experiment": exp.raw,
                    "prompts": {pid: {"rendered": prompts[pid].render(), "kind": prompts[pid].kind,
                                      "answer": prompts[pid].answer, "gt": prompts[pid].gt,
                                      "format": prompts[pid].format,
                                      "response_format": prompts[pid].response_format_name}
                                for pid in sorted({p for _, p in exp.cases})},
                    "dataset": {img: dataset[img] for img in exp.variants},
                    "sessions": []}
    manifest["sessions"].append(session)
    manifest.update(app={"git_commit": git_commit()}, fake=backend.fake,
                    backend={"model": backend.model, "metadata": backend.metadata, "profile": backend.profile,
                             "version": backend.version},
                    environment={"python": sys.version.split()[0], "platform": platform.platform(),
                                 "nim_image": settings.nim_image, "nim_image_digest": settings.nim_image_digest,
                                 "host_gpu": settings.host_gpu})
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    variants = VariantCache(exp, dataset, Path(sample_dir), out)
    seq = sent = errors = 0
    recent: list[bool] = []
    first_seen: set[str] = set()
    t_session = time.perf_counter()
    with results_path.open("a", encoding="utf-8") as f:
        for t in plan:
            if t["id"] in done:
                continue
            if max_requests is not None and sent >= max_requests:
                log(f"stopping: max_requests={max_requests} reached")
                break
            img, variant, vdesc = variants.get(t["image"], t["variant"])
            prompt = prompts[t["prompt"]]
            params, extra = exp.params(t["condition"])
            text = prompt.render()
            first_for_image = vdesc["sha256"] not in first_seen
            first_seen.add(vdesc["sha256"])
            started = _now()
            resp = client.chat(img, text, params, prompt.response_format, extra=extra or None)
            sent += 1
            rec = {**t, "label": label, "session_started_at": session["started_at"], "seq_in_session": seq,
                   "first_request_for_input_in_session": first_for_image, "started_at": started,
                   "elapsed_s": resp.elapsed_s, "kind": prompt.kind, "prompt_text": text,
                   "prompt_format": prompt.format, "params": params.to_dict(), "extra": extra,
                   "response_format": prompt.response_format_name, "input": vdesc,
                   "finish_reason": resp.finish_reason, "usage": resp.usage, "model": resp.model,
                   "content": resp.content, "error": resp.error}
            seq += 1
            if not resp.ok:
                rec["status"] = "api_error"
                errors += 1
            elif resp.finish_reason == "length":
                rec["status"] = "truncated"
            else:
                rec["status"] = "ok"
            if resp.ok:
                reasoning, answer = split_reasoning(resp.content)
                rec["answer"] = answer
                rec["reasoning"] = resp.reasoning_content or reasoning or None
                if prompt.kind == "grounding":
                    g = parse_grounding(answer, prompt.target, img.width, img.height)
                    rec["grounding"] = {"status": "truncated" if rec["status"] == "truncated" else g.status,
                                        "detail": g.detail,
                                        "boxes": [{**b.__dict__,
                                                   "bbox_orig": variant.to_original(b.bbox_px) if b.bbox_px else None}
                                                  for b in g.boxes]}
                else:
                    rec["normalized"] = normalise(answer, prompt.answer)
            rec["response"] = resp.body if isinstance(resp.body, dict) else {"text": resp.body}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            recent = (recent + [resp.ok])[-20:]
            if len(recent) >= 10 and recent.count(False) / len(recent) > stop_error_rate:
                log(f"stopping: {recent.count(False)} of the last {len(recent)} requests failed")
                break
            if sent % 50 == 0:
                log(f"[{exp.id}/{label}] {sent} sent, {errors} errors, {time.perf_counter() - t_session:.0f}s")

    session.update(finished_at=_now(), sent=sent, api_errors=errors,
                   wall_s=round(time.perf_counter() - t_session, 1), metrics_after=nim_request_counters(client))
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"[{exp.id}/{label}] done: {sent} sent ({len(done)} skipped as already done), {errors} API errors, "
        f"{session['wall_s']} s")
    return out
