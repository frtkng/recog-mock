"""MVP2.1 experiment CLI.

  python -m cosmos_mvp.exp plan EXP.yaml [...]             trials, requests, estimated GPU time
  python -m cosmos_mvp.exp run EXP.yaml --label L [--max-requests N] [--samples DIR] [--out DIR]
  python -m cosmos_mvp.exp variants EXP.yaml --out DIR      write the input images only (no NIM)
  python -m cosmos_mvp.exp analyze RESULT_DIR [...] --out summary.json
  python -m cosmos_mvp.exp fetch [--samples DIR]           download dataset images that have a source URL / COCO id

EXP.yaml may be a bare name of a file in cosmos_mvp/exp/configs/mvp2.1/.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from ..config import Settings
from . import analyze, runner, spec


def _exp_path(name: str) -> Path:
    p = Path(name)
    if p.exists():
        return p
    q = spec.CONFIG_DIR / (name if name.endswith(".yaml") else f"{name}.yaml")
    if q.exists():
        return q
    raise SystemExit(f"no experiment file {name}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m cosmos_mvp.exp", description=__doc__.split("\n\n")[0])
    ap.add_argument("--prompts", default=None)
    ap.add_argument("--dataset", default=None)
    ap.add_argument("--gt", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("experiments", nargs="+")
    r = sub.add_parser("run")
    r.add_argument("experiment")
    r.add_argument("--label", required=True)
    r.add_argument("--max-requests", type=int)
    r.add_argument("--samples", default=None, help="sample directory (default <output>/../samples)")
    r.add_argument("--out", default=None, help="output root (default <COSMOS_OUTPUT_DIR>/exp)")
    r.add_argument("--nim-url")
    r.add_argument("--allow-fake", action="store_true", help="tests only")
    v = sub.add_parser("variants")
    v.add_argument("experiment")
    v.add_argument("--out", required=True)
    v.add_argument("--samples", required=True)
    fe = sub.add_parser("fetch")
    fe.add_argument("--samples", default=None)
    a = sub.add_parser("analyze")
    a.add_argument("dirs", nargs="+")
    a.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    prompts = spec.load_prompts(args.prompts)
    dataset = spec.load_dataset(args.dataset)
    if args.cmd == "plan":
        total_req = total_s = 0.0
        for name in args.experiments:
            exp = spec.load_experiment(_exp_path(name), prompts, dataset)
            t = spec.trials(exp)
            s = spec.estimate_seconds(exp, prompts)
            total_req += len(t)
            total_s += s
            imgs = {x["image"] for x in t}
            print(f"{exp.id}: {len(t)} requests ({len(exp.cases)} image-prompt cases, "
                  f"{sum(len(v) for v in exp.variants.values())} image variants, {len(exp.conditions)} conditions, "
                  f"x{exp.repeats} repeats, order {exp.order}, {len(imgs)} images) ~{s / 60:.1f} min")
        print(f"TOTAL: {int(total_req)} requests, ~{total_s / 60:.1f} min of inference")
        return 0
    if args.cmd == "variants":
        exp = spec.load_experiment(_exp_path(args.experiment), prompts, dataset)
        cache = runner.VariantCache(exp, dataset, Path(args.samples), Path(args.out))
        for img in exp.variants:
            for vid in exp.variants[img]:
                _, _, d = cache.get(img, vid)
                print(img, vid, d["size"], d["sha256"][:12])
        return 0
    if args.cmd == "fetch":
        import time
        import urllib.request
        from .transforms import sha256
        root = Path(args.samples) if args.samples else Settings.from_env().output_dir / "samples"
        opener = urllib.request.build_opener()
        opener.addheaders = [("User-Agent", "recog-mock-samples/1.0")]
        for key, e in dataset.items():
            url = e.get("url") or (f"http://images.cocodataset.org/val2017/{int(e['coco_id']):012d}.jpg" if e.get("coco_id") else None)
            path = root / e["file"]
            if path.exists() and sha256(path.read_bytes()) == e["sha256"]:
                continue
            if not url:
                print(f"{key}: missing {path} (fetch it with python -m cosmos_mvp.samples fetch)", file=sys.stderr)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            data = opener.open(url, timeout=60).read()
            if sha256(data) != e["sha256"]:
                raise SystemExit(f"{key}: SHA-256 mismatch for {url}; not saved")
            path.write_bytes(data)
            print(f"{key}: {path}")
            time.sleep(0.5)
        return 0
    if args.cmd == "analyze":
        results = analyze.load_results(args.dirs)
        meta = {pid: {"gt": p.gt} for pid, p in prompts.items()}
        summary = analyze.summarize(results, spec.load_gt(args.gt), meta)
        Path(args.out).write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        for row in summary["by_condition"]:
            print(json.dumps(row, ensure_ascii=False))
        return 0
    settings = Settings.from_env()
    if args.nim_url:
        settings = replace(settings, nim_url=args.nim_url.rstrip("/"))
    exp = spec.load_experiment(_exp_path(args.experiment), prompts, dataset)
    out_root = Path(args.out) if args.out else settings.output_dir / "exp"
    samples = Path(args.samples) if args.samples else settings.output_dir / "samples"
    runner.run(exp, prompts, dataset, samples, settings, out_root, args.label, max_requests=args.max_requests,
               allow_fake=args.allow_fake, log=lambda m: print(m, file=sys.stderr, flush=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
