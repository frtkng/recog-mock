"""Command-line evaluation of one image or a real/generated pair (no UI).

  python -m cosmos_mvp.cli info
  python -m cosmos_mvp.cli single IMG [--targets "person,car"] [--preset ped.count ...]
                                      [--category traffic_lights] [-q "free question"] [--repeat 3]
  python -m cosmos_mvp.cli pair REAL GEN [same options] [--meta real.scene_id=s1 ...]
  python -m cosmos_mvp.cli presets          # list categories and question ids

The NIM URL comes from --nim-url or COSMOS_NIM_URL (default http://127.0.0.1:8000).
Prints a JSON summary and writes the run directory (manifest.json, CSV, images, zip).
Exit code 0 when every request succeeded, 1 when any API error occurred, 2 on usage errors.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace

from .client import NimClient
from .config import GROUNDING_MODES, InferenceParams, Settings
from .evaluate import EvalRequest, evaluate
from .grounding import DEFAULT_TEMPLATE
from .images import ImageError, load_image
from .store import save_run, zip_path
from .vqa import load_presets


def _params(a) -> InferenceParams:
    p = InferenceParams()
    for k in ("max_tokens", "temperature", "top_p", "top_k", "seed"):
        if getattr(a, k) is not None:
            p = replace(p, **{k: getattr(a, k)})
    if a.thinking:
        p = replace(p, enable_thinking=True)
    return p


def _meta(items: list[str], roles: list[str]) -> dict:
    out: dict = {r: {} for r in roles}
    for it in items or []:
        key, _, value = it.partition("=")
        role, _, field = key.partition(".")
        if role not in out or not field or not _:
            raise SystemExit(f"--meta expects ROLE.FIELD=VALUE with ROLE in {roles}: {it!r}")
        out[role][field] = value
    return out


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m cosmos_mvp.cli", description=__doc__.split("\n\n")[0])
    ap.add_argument("--nim-url")
    ap.add_argument("--out", help="output directory (default COSMOS_OUTPUT_DIR or outputs/mvp2)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="show what answers at the NIM URL")
    sub.add_parser("presets", help="list preset categories and question ids")
    for name, nargs in (("single", 1), ("pair", 2)):
        sp = sub.add_parser(name)
        sp.add_argument("images", nargs=nargs, metavar="REAL GEN" if nargs == 2 else "IMG")
        sp.add_argument("--targets", default="", help="comma-separated grounding targets")
        sp.add_argument("--preset", action="append", default=[], help="question id (repeatable)")
        sp.add_argument("--category", action="append", default=[], help="all questions of a category")
        sp.add_argument("-q", "--question", action="append", default=[], help="free-form question")
        sp.add_argument("--repeat", type=int, default=1)
        sp.add_argument("--grounding-mode", choices=GROUNDING_MODES, default="prompt")
        sp.add_argument("--grounding-template", default=DEFAULT_TEMPLATE)
        sp.add_argument("--meta", action="append", default=[], help="ROLE.FIELD=VALUE, e.g. real.scene_id=s1")
        for k, t in (("max_tokens", int), ("temperature", float), ("top_p", float), ("top_k", int), ("seed", int)):
            sp.add_argument("--" + k.replace("_", "-"), dest=k, type=t)
        sp.add_argument("--thinking", action="store_true", help="enable native thinking")
    return ap


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    settings = Settings.from_env()
    if a.nim_url:
        settings = replace(settings, nim_url=a.nim_url.rstrip("/"))
    if a.out:
        from pathlib import Path
        settings = replace(settings, output_dir=Path(a.out))
    client = NimClient(settings.nim_url, settings.request_timeout_s)

    if a.cmd == "info":
        print(json.dumps(client.describe().to_dict(), indent=2, ensure_ascii=False))
        return 0
    catalog = load_presets(settings.presets_dir)
    if a.cmd == "presets":
        for c in catalog.categories:
            print(f"{c.id}: {c.title}")
            for q in c.questions:
                print(f"  {q.id}: {q.text}")
        return 0

    questions = [catalog.question(q) for q in a.preset]
    for cid in a.category:
        questions += catalog.category(cid).questions
    questions += [catalog.resolve(q) for q in a.question]
    req = EvalRequest(targets=[t.strip() for t in a.targets.split(",") if t.strip()], questions=questions,
                      params=_params(a), grounding_mode=a.grounding_mode, grounding_template=a.grounding_template,
                      repeat=a.repeat)
    roles = ["single"] if a.cmd == "single" else ["real", "generated"]
    try:
        images = {r: load_image(p) for r, p in zip(roles, a.images)}
        req.validate()
    except (ImageError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    backend = client.describe()
    if not backend.reachable:
        print(f"error: NIM unreachable at {settings.nim_url}: {backend.error}", file=sys.stderr)
        return 1
    print(f"backend: {backend.label}", file=sys.stderr)

    def progress(done: int, total: int, label: str) -> None:
        print(f"[{done}/{total}] {label}", file=sys.stderr)

    run = evaluate(client, images, req, backend, settings, _meta(a.meta, roles), progress)
    run_dir = save_run(run, images, settings.output_dir)
    statuses: dict = {}
    for res in run["results"].values():
        for item in res["grounding"] + res["vqa"]:
            statuses[item["status"]] = statuses.get(item["status"], 0) + 1
    summary = {"run_id": run["run_id"], "fake": run["fake"], "backend": run["backend_label"],
               "run_dir": str(run_dir), "zip": str(zip_path(run_dir)), "elapsed_s": run["elapsed_s"],
               "statuses": statuses}
    if run["mode"] == "pair":
        summary["comparison"] = run["comparison"]["per_repeat"][0]["summary"] if req.targets else None
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 1 if statuses.get("api_error") else 0


if __name__ == "__main__":
    sys.exit(main())
