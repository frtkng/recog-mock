"""Aggregate experiment results: repeatability, sensitivity and accuracy.

Group = (experiment, label, image, variant, prompt, condition); its members are the
repeats. Repeats of one image are not independent samples: per-condition aggregates
report the number of groups and of distinct images next to every rate.

Accuracy uses only ground truth with status confirmed / public (spec.scorable_gt).
"Accuracy over all" counts unable / parse errors / API errors as wrong; "accuracy over
answered" excludes them -- both are reported, never only the second.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from app.metrics import iou

from .spec import scorable_gt


def load_results(dirs: list[str | Path]) -> list[dict]:
    out = []
    for d in dirs:
        p = Path(d) / "results.jsonl"
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(json.loads(line))
    # a retried trial: keep the last record of an id
    last = {}
    for r in out:
        last[(r["experiment"], r["label"], r["id"])] = r
    return list(last.values())


def _mode(values: list) -> tuple[object, float]:
    if not values:
        return None, 0.0
    c = Counter(json.dumps(v, sort_keys=True) for v in values)
    key, n = c.most_common(1)[0]
    return json.loads(key), n / len(values)


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    return round(v[min(len(v) - 1, int(round(q * (len(v) - 1))))], 3)


def match_iou(a: list[list[float]], b: list[list[float]]) -> float | None:
    """Mean IoU of a greedy one-to-one matching; unmatched boxes count as IoU 0.
    None when both lists are empty (nothing to compare)."""
    if not a and not b:
        return None
    pairs = sorted(((iou(tuple(x), tuple(y)), i, j) for i, x in enumerate(a) for j, y in enumerate(b)), reverse=True)
    used_a, used_b, total = set(), set(), 0.0
    for v, i, j in pairs:
        if i in used_a or j in used_b:
            continue
        used_a.add(i)
        used_b.add(j)
        total += v
    return round(total / max(len(a), len(b)), 4)


def pr_counts(gt_boxes: list[list[float]], pred: list[list[float]], thr: float = 0.5) -> tuple[int, int, int]:
    """(TP, FP, FN) with a greedy one-to-one matching at IoU >= thr."""
    pairs = sorted(((iou(tuple(g), tuple(p)), i, j) for i, g in enumerate(gt_boxes) for j, p in enumerate(pred)),
                   reverse=True)
    used_g, used_p, tp = set(), set(), 0
    for v, i, j in pairs:
        if v < thr:
            break
        if i in used_g or j in used_p:
            continue
        used_g.add(i)
        used_p.add(j)
        tp += 1
    return tp, len(pred) - tp, len(gt_boxes) - tp


def _boxes(r: dict) -> list[list[float]]:
    return [b["bbox_orig"] for b in (r.get("grounding") or {}).get("boxes", []) if b.get("valid") and b.get("bbox_orig")]


def _comparable(r: dict) -> bool:
    """A grounding answer that can be compared: complete (not truncated at max_tokens, no API error)
    and parsed as boxes or as an explicit empty list. Truncated answers keep their partial boxes for
    inspection, but are never compared or scored (MVP2 rule)."""
    return (r["status"] not in ("truncated", "api_error")
            and (r.get("grounding") or {}).get("status") in ("detected", "none_detected"))


def group_key(r: dict) -> tuple:
    return (r["experiment"], r["label"], r["image"], r["variant"], r["prompt"], r["condition"])


def summarize_group(rs: list[dict], gt: dict, gt_key: str | None) -> dict:
    rs = sorted(rs, key=lambda r: r["repeat"])
    n = len(rs)
    lat = [r["elapsed_s"] for r in rs if r["status"] != "api_error"]
    out = {"n": n, "api_error": sum(r["status"] == "api_error" for r in rs),
           "truncated": sum(r["status"] == "truncated" for r in rs),
           "latency_median": _pct(lat, 0.5), "latency_p95": _pct(lat, 0.95),
           "first_request_for_input": [r.get("first_request_for_input_in_session") for r in rs]}
    raw = [r.get("answer") if r["status"] != "api_error" else None for r in rs]
    _, out["exact_mode_share"] = _mode(raw)
    out["distinct_raw"] = len({json.dumps(x) for x in raw})
    if rs and rs[0]["kind"] == "grounding":
        st = [(r.get("grounding") or {}).get("status", r["status"]) for r in rs]
        counts = [len(_boxes(r)) if s == "detected" else (0 if s == "none_detected" else None) for r, s in zip(rs, st)]
        valid_counts = [c for c in counts if c is not None]
        out.update(statuses=dict(Counter(st)), counts=counts,
                   count_min=min(valid_counts) if valid_counts else None,
                   count_max=max(valid_counts) if valid_counts else None,
                   parse_error=sum(s in ("parse_error", "absent_answer", "unable") for s in st))
        comp = [r for r in rs if _comparable(r)]
        out["comparable"] = [_comparable(r) for r in rs]
        ious = [match_iou(_boxes(comp[0]), _boxes(r)) for r in comp[1:]] if comp else []
        ious = [v for v in ious if v is not None]
        out["repeat_iou_vs_first"] = round(statistics.mean(ious), 4) if ious else None
        later = [_boxes(r) for r in comp[1:]]
        pair = [match_iou(later[i], later[j]) for i in range(len(later)) for j in range(i + 1, len(later))]
        pair = [v for v in pair if v is not None]
        out["repeat_iou_among_later"] = round(statistics.mean(pair), 4) if pair else None
        singles = [_boxes(r)[0] for r in comp if len(_boxes(r)) == 1]
        if len(singles) >= 2:
            cx = [(b[0] + b[2]) / 2 for b in singles]
            cy = [(b[1] + b[3]) / 2 for b in singles]
            out["center_std_px"] = round((statistics.pstdev(cx) ** 2 + statistics.pstdev(cy) ** 2) ** 0.5, 2)
        out["boxes"] = [_boxes(r) for r in rs]
        gt_boxes = scorable_gt(gt, rs[0]["image"], gt_key) if gt_key else None
        if gt_boxes is not None:
            out["gt_box_iou"] = [match_iou(gt_boxes, b) for b in out["boxes"]]
            counts_pr = [pr_counts(gt_boxes, b) for b, s in zip(out["boxes"], st) if s in ("detected", "none_detected")]
            out["gt_count"] = len(gt_boxes)
            out["tp"], out["fp"], out["fn"] = (sum(c[i] for c in counts_pr) for i in range(3))
            out["scored_repeats"] = len(counts_pr)
        return out
    norm = [(r.get("normalized") or {"value": None, "kind": "api_error"}) for r in rs]
    values = [x.get("value") for x in norm]
    kinds = [x.get("kind") for x in norm]
    mode, share = _mode(values)
    out.update(values=values, kinds=kinds, norm_mode=mode, norm_mode_share=round(share, 4),
               distinct_norm=len({json.dumps(v) for v in values}),
               unable=kinds.count("unable"), parse_error=kinds.count("parse_error"),
               first_matches_mode_of_rest=(None if n < 3 else
                                           json.dumps(values[0]) == json.dumps(_mode(values[1:])[0])))
    truth = scorable_gt(gt, rs[0]["image"], gt_key)
    if truth is not None:
        correct = [str(v).lower() == str(truth).lower() for v in values]
        answered = [c for c, k in zip(correct, kinds) if k == "ok"]
        out.update(gt=truth, correct=sum(correct), accuracy_all=round(sum(correct) / n, 4),
                   accuracy_answered=round(sum(answered) / len(answered), 4) if answered else None)
    return out


def summarize(results: list[dict], gt: dict, prompts_meta: dict | None = None) -> dict:
    groups = defaultdict(list)
    for r in results:
        groups[group_key(r)].append(r)
    gsum = []
    for key, rs in sorted(groups.items()):
        exp, label, image, variant, prompt, cond = key
        gt_key = (prompts_meta or {}).get(prompt, {}).get("gt")
        if gt_key is None and prompt.startswith("rtdetr."):
            gt_key = "boxes." + prompt.split(".", 1)[1]     # experiment F: RT-DETR class groups
        s = summarize_group(rs, gt, gt_key)
        gsum.append({"experiment": exp, "label": label, "image": image, "variant": variant, "prompt": prompt,
                     "condition": cond, "kind": rs[0]["kind"], "prompt_format": rs[0].get("prompt_format", ""), **s})
    return {"groups": gsum, "by_condition": by_condition(gsum), "sensitivity": sensitivity(gsum, groups)}


def by_condition(gsum: list[dict]) -> list[dict]:
    agg = defaultdict(list)
    for g in gsum:
        agg[(g["experiment"], g["label"], g["condition"], g["kind"])].append(g)
    out = []
    for (exp, label, cond, kind), gs in sorted(agg.items()):
        row = {"experiment": exp, "label": label, "condition": cond, "kind": kind, "groups": len(gs),
               "images": len({g["image"] for g in gs}), "requests": sum(g["n"] for g in gs),
               "api_error": sum(g["api_error"] for g in gs), "truncated": sum(g["truncated"] for g in gs),
               "latency_median": _pct([g["latency_median"] for g in gs if g["latency_median"] is not None], 0.5)}
        if kind == "vqa":
            row["norm_mode_share_mean"] = round(statistics.mean(g["norm_mode_share"] for g in gs), 4)
            row["exact_mode_share_mean"] = round(statistics.mean(g["exact_mode_share"] for g in gs), 4)
            row["all_repeats_same_norm"] = sum(g["distinct_norm"] == 1 for g in gs)
            row["unable_rate"] = round(sum(g["unable"] for g in gs) / row["requests"], 4)
            row["parse_error_rate"] = round(sum(g["parse_error"] for g in gs) / row["requests"], 4)
            scored = [g for g in gs if "accuracy_all" in g]
            row["scored_groups"] = len(scored)
            if scored:
                row["accuracy_all"] = round(sum(g["correct"] for g in scored) / sum(g["n"] for g in scored), 4)
        else:
            ious = [g["repeat_iou_vs_first"] for g in gs if g.get("repeat_iou_vs_first") is not None]
            later = [g["repeat_iou_among_later"] for g in gs if g.get("repeat_iou_among_later") is not None]
            row["repeat_iou_vs_first_mean"] = round(statistics.mean(ious), 4) if ious else None
            row["repeat_iou_among_later_mean"] = round(statistics.mean(later), 4) if later else None
            row["count_varies"] = sum(g["count_min"] != g["count_max"] for g in gs)
            scored = [g for g in gs if "tp" in g]
            if scored:
                tp, fp, fn = (sum(g[k] for g in scored) for k in ("tp", "fp", "fn"))
                row.update(scored_groups=len(scored), tp=tp, fp=fp, fn=fn,
                           precision=round(tp / (tp + fp), 4) if tp + fp else None,
                           recall=round(tp / (tp + fn), 4) if tp + fn else None)
            row["parse_error_rate"] = round(sum(g["parse_error"] for g in gs) / row["requests"], 4)
        out.append(row)
    return out


def sensitivity(gsum: list[dict], groups: dict) -> list[dict]:
    """Each variant against the reference variant of the same image/prompt/condition.

    VQA: share of the variant's repeats whose normalised value differs from the reference
    mode, next to the reference's own disagreement (1 - its mode share) as the noise floor.
    Grounding: matched IoU of every variant repeat with the reference's first repeat, next
    to the reference's own repeat IoU.
    """
    index = {(g["experiment"], g["label"], g["image"], g["prompt"], g["condition"], g["variant"]): g for g in gsum}
    out = []
    for g in gsum:
        ref_variant = "orig"
        if g["variant"] == ref_variant:
            continue
        ref = index.get((g["experiment"], g["label"], g["image"], g["prompt"], g["condition"], ref_variant))
        if not ref:
            continue
        row = {k: g[k] for k in ("experiment", "label", "image", "prompt", "condition", "variant", "kind")}
        if g["kind"] == "vqa":
            row["change_rate"] = round(sum(json.dumps(v) != json.dumps(ref["norm_mode"]) for v in g["values"]) / g["n"], 4)
            row["noise_floor"] = round(1 - ref["norm_mode_share"], 4)
            row["variant_mode"], row["reference_mode"] = g["norm_mode"], ref["norm_mode"]
            row["variant_unable"] = g["unable"]
            if "accuracy_all" in g:
                row["accuracy_all"], row["reference_accuracy_all"] = g["accuracy_all"], ref.get("accuracy_all")
        else:
            ref_ok = [b for b, ok in zip(ref["boxes"], ref.get("comparable", [True] * len(ref["boxes"]))) if ok]
            mine = [b for b, ok in zip(g["boxes"], g.get("comparable", [True] * len(g["boxes"]))) if ok]
            vals = [match_iou(ref_ok[0], b) for b in mine] if ref_ok else []
            vals = [v for v in vals if v is not None]
            row["iou_to_reference_median"] = round(statistics.median(vals), 4) if vals else None
            row["reference_repeat_iou"] = ref.get("repeat_iou_vs_first")
            row["counts"], row["reference_counts"] = g["counts"], ref["counts"]
        out.append(row)
    return out
