"""MVP2.1 HTML report (docs/mvp2.1/report/index.html) from the analysed experiment results.

  python -m cosmos_mvp.exp.report [--evidence docs/mvp2.1/evidence] [--out docs/mvp2.1/report]

Inputs (evidence/): summary_<experiment>.json (python -m cosmos_mvp.exp analyze), the hand-written
findings (findings.yaml: executive summary, method, hypothesis verdicts, remaining work) and the case
images (cases/*.jpg + cases/cases.json from python -m cosmos_mvp.exp.cases). Every number in the
tables and charts comes from the summary files; findings.yaml only holds prose. Missing experiments
are shown as not run.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import yaml

from .charts import CHART_CSS, bar_chart, line_chart

ROOT = Path(__file__).resolve().parents[2]
CSS = """
:root{--bg:#fff;--fg:#191919;--muted:#666;--line:#e2e2e2;--panel:#f6f7f9;--accent:#c2410c;--band:rgba(37,125,224,.12);
--chg:#fff1d6;--chg-fg:#7a4a00;--good:#0a7a2a;--bad:#c62828;--warn:#9a6700;color-scheme:light}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#16181b;--fg:#ececec;--muted:#a0a0a0;--line:#33373d;
--panel:#1f2226;--accent:#fb923c;--band:rgba(51,140,237,.18);--chg:#3a2c12;--chg-fg:#f5c26b;--good:#4ade80;--bad:#f87171;
--warn:#e3b341;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#16181b;--fg:#ececec;--muted:#a0a0a0;--line:#33373d;--panel:#1f2226;--accent:#fb923c;
--band:rgba(51,140,237,.18);--chg:#3a2c12;--chg-fg:#f5c26b;--good:#4ade80;--bad:#f87171;--warn:#e3b341;color-scheme:dark}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.65 system-ui,-apple-system,"Segoe UI","Hiragino Sans","Noto Sans JP",Meiryo,sans-serif}
.wrap{max-width:1120px;margin:0 auto;padding:24px 16px 64px}header{border-bottom:1px solid var(--line);padding-bottom:14px}
h1{font-size:1.6rem;margin:.2em 0;line-height:1.3}h2{font-size:1.25rem;margin:2.2em 0 .6em;padding-top:.6em;border-top:1px solid var(--line)}
h3{font-size:1.05rem;margin:1.6em 0 .4em}p{margin:.5em 0}.muted{color:var(--muted)}a{color:var(--accent)}
code{font-size:.88em;background:var(--panel);padding:.05em .35em;border-radius:4px;overflow-wrap:anywhere}
nav.toc{background:var(--panel);border-radius:10px;padding:10px 16px;margin:14px 0;columns:2;column-gap:28px;font-size:.92rem}
nav.toc a{display:block;color:var(--fg);text-decoration:none}@media (max-width:640px){nav.toc{columns:1}}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:14px 0}
.kpi{background:var(--panel);border-radius:10px;padding:10px 14px}.kpi b{display:block;font-size:1.35rem}.kpi span{color:var(--muted);font-size:.85rem}
.tw{overflow-x:auto;margin:.6em 0}table{border-collapse:collapse;width:100%;font-size:.86rem}
th,td{border-bottom:1px solid var(--line);padding:5px 8px;text-align:left;vertical-align:top}
th{background:var(--panel);font-weight:600;white-space:nowrap}td.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
td.chg{background:var(--chg);color:var(--chg-fg)}td.ref{font-weight:600}
.note{border-left:4px solid var(--accent);background:var(--panel);padding:8px 12px;border-radius:0 8px 8px 0;margin:.8em 0}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(420px,100%),1fr));gap:18px;margin:.6em 0}
figure{margin:.6em 0}figure img{width:100%;height:auto;border:1px solid var(--line);border-radius:8px}
figcaption{font-size:.85rem;color:var(--muted)}figcaption b{color:var(--fg)}
.v-sup{color:var(--good);font-weight:700}.v-not{color:var(--bad);font-weight:700}.v-und{color:var(--warn);font-weight:700}
.v-par{color:var(--warn);font-weight:700}
footer{margin-top:48px;color:var(--muted);font-size:.85rem;border-top:1px solid var(--line);padding-top:10px}
""" + CHART_CSS

IMG = {"niigata_road": "新潟", "seattle_street": "シアトル", "speed35": "速度35", "intersection_night": "夜の交差点",
       "shibuya_crossing": "渋谷"}
VERDICT = {"sup": "支持", "not": "支持されない", "par": "一部支持", "und": "判断できない"}


def esc(x) -> str:
    return html.escape("" if x is None else str(x))


def table(head, rows) -> str:
    return ('<div class="tw"><table><thead><tr>' + "".join(f"<th>{esc(h)}</th>" for h in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(c if str(c).startswith("<td") else f"<td>{esc(c)}</td>" for c in r) + "</tr>"
                      for r in rows) + "</tbody></table></div>")


def num(v, fmt="{:.3f}") -> str:
    return f'<td class="num">{"" if v is None else (fmt.format(v) if isinstance(v, float) else v)}</td>'


def natural(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(s))]


def load(evidence: Path) -> dict[str, dict]:
    out = {}
    for p in sorted(evidence.glob("summary_*.json")):
        out[p.stem[len("summary_"):]] = json.loads(p.read_text(encoding="utf-8"))
    return out


def rows_of(s: dict | None, key: str) -> list[dict]:
    return s.get(key, []) if s else []


def mean(vals) -> float | None:
    vals = [v for v in vals if v is not None]
    return round(statistics.mean(vals), 4) if vals else None


def img(name: str) -> str:
    return IMG.get(name, name.replace("coco_", "COCO "))


def qname(prompt: str) -> str:
    """Prompt id without the format suffix: speed_limit_value.b4 -> speed_limit_value, g.car.g1 -> car (g1)."""
    if prompt.startswith("g."):
        _, target, tmpl = prompt.split(".", 2)
        return f"{target} ({tmpl})"
    head, _, last = prompt.rpartition(".")
    return head if head and re.fullmatch(r"b\d\w*", last) else prompt


# ---------------------------------------------------------------- cells
def vqa_text(g: dict) -> str:
    v = g.get("norm_mode")
    if v is None:
        kinds = [k for k in g.get("kinds", []) if k]
        k = max(set(kinds), key=kinds.count) if kinds else ""
        v = {"unable": "（回答不能）", "parse_error": "（解析エラー）", "free": "（自由記述）"}.get(k, "（なし）")
        if g.get("truncated") and g.get("truncated") == g.get("n"):
            v = "（打ち切り）"
    share, n = g.get("norm_mode_share"), g.get("n") or 0
    if share is not None and share < 1 and n:
        v = f"{v} ({round(share * n)}/{n})"
    return str(v)


def grounding_text(g: dict, iou: float | None = None, latency: bool = False) -> str:
    n, tr = g.get("n") or 0, g.get("truncated") or 0
    counts = [c for c in g.get("counts", []) if c is not None]
    if n and tr == n:
        t = "打ち切り"
    else:
        t = (f"{counts[0]} 件" if len(set(counts)) == 1 else "/".join(map(str, counts)) + " 件") if counts else "—"
        if tr:
            t += f" · 打ち切り {tr}"
    if iou is not None:
        t += f" · IoU {iou:.2f}"
    if latency and g.get("latency_median") is not None:
        t += f" · {g['latency_median']:.1f} s"
    return t


def cell(g: dict | None, ref: dict | None = None, iou: float | None = None, latency: bool = False, is_ref: bool = False) -> str:
    if g is None:
        return "<td></td>"
    if g["kind"] == "vqa":
        t = vqa_text(g)
        changed = ref is not None and not is_ref and (g.get("norm_mode") != ref.get("norm_mode")
                                                       or (g.get("norm_mode") is None and vqa_text(g) != vqa_text(ref)))
    else:
        t = grounding_text(g, iou, latency)
        rc = [c for c in (ref or {}).get("counts", []) if c is not None]
        gc = [c for c in g.get("counts", []) if c is not None]
        changed = ref is not None and not is_ref and ((iou is not None and iou < 0.9) or sorted(set(gc)) != sorted(set(rc))
                                                       or (g.get("truncated") or 0) != (ref.get("truncated") or 0))
    cls = "chg" if changed else ("ref" if is_ref else "")
    return f'<td class="{cls}">{esc(t)}</td>'


def matrix(s: dict | None, *, col: str = "variant", ref: str | None = None, cols: list[str] | None = None,
           row_key=None, col_label=None, latency: bool = False, first_head=("画像", "質問 / 対象")) -> str:
    """Rows = (image, prompt) [or row_key(g)], columns = the values of `col`; each cell is the answer
    (VQA: normalised mode, (k/n) when the repeats disagree; Grounding: box count, IoU to the original
    image's boxes). Cells that differ from the `ref` column are highlighted."""
    if not s:
        return '<p class="muted">未実施。</p>'
    groups = rows_of(s, "groups")
    row_key = row_key or (lambda g: (img(g["image"]), qname(g["prompt"])))
    cols = cols or sorted({g[col] for g in groups}, key=natural)
    if ref in cols:
        cols = [ref] + [c for c in cols if c != ref]
    cells, order = {}, []
    for g in groups:
        k = row_key(g)
        if k not in order:
            order.append(k)
        cells[(k, g[col])] = g
    sens = {(r["image"], r["prompt"], r["variant"], r["condition"]): r.get("iou_to_reference_median")
            for r in rows_of(s, "sensitivity") if r["kind"] == "grounding"}
    rows = []
    for k in order:
        refg = cells.get((k, ref)) if ref else None
        r = list(k)
        for c in cols:
            g = cells.get((k, c))
            iou = sens.get((g["image"], g["prompt"], g["variant"], g["condition"])) if g and col == "variant" else None
            r.append(cell(g, refg, iou, latency, is_ref=(c == ref)))
        rows.append(r)
    head = list(first_head) + [col_label(c) if col_label else c for c in cols]
    return table(head, rows)


def legend_note(ref_label: str) -> str:
    return (f'<p class="muted">色付きのセルは「{esc(ref_label)}」と異なる回答（VQA: 正規化した最頻値、Grounding: 件数・打ち切りの違い、'
            "または元画像との IoU が 0.9 未満）。(k/n) は n 回の反復のうち最頻値が k 回。IoU は元画像の箱との対応づけ IoU の中央値。</p>")


# ---------------------------------------------------------------- sections
def section_a(S: dict) -> str:
    out = ['<h2 id="exp-a">実験 A: 再現性と推論パラメータ（H1）</h2>']
    a1 = S.get("A1_temperature")
    out.append('<h3 id="exp-a1">A1: temperature ごとの回答（同じリクエストを 5 回連続、seed 0）</h3>')
    if not a1:
        out.append('<p class="muted">未実施。</p>')
    else:
        out.append('<p>どの temperature でも 5 回の反復はほぼ同じ回答になった。変わったのは <b>temperature ごとの回答そのもの</b>。'
                   "temperature 0.0〜0.1 では出力が繰り返しになり、上限（4,096 トークン）で打ち切られる組があった。</p>")
        out.append(matrix(a1, col="condition", ref="t0.7", latency=True,
                          col_label=lambda c: f"temperature {c[1:]}" + "（MVP2）" * (c == "t0.7")))
        out.append(legend_note("temperature 0.7（MVP2 の設定）"))
        rows = []
        bc = rows_of(a1, "by_condition")
        for t in sorted({r["condition"] for r in bc}, key=natural):
            v = next((r for r in bc if r["condition"] == t and r["kind"] == "vqa"), {})
            g = next((r for r in bc if r["condition"] == t and r["kind"] == "grounding"), {})
            rows.append([t[1:], f'{v.get("all_repeats_same_norm", "")}/{v.get("groups", "")}', num(v.get("exact_mode_share_mean")),
                         num(g.get("repeat_iou_vs_first_mean")), num(g.get("repeat_iou_among_later_mean")),
                         num((v.get("truncated") or 0) + (g.get("truncated") or 0), "{}"),
                         num(v.get("latency_median")), num(g.get("latency_median"))])
        out.append(table(["temperature", "VQA: 5 回とも同じ組", "VQA 文字列一致", "Grounding IoU（1 回目基準）",
                          "IoU（2〜5 回目同士）", "打ち切り件数", "VQA 秒", "Grounding 秒"], rows))
    out.append('<h3 id="exp-a3">A3: seed を変えたときの回答（seed 1〜4）</h3>')
    a3 = S.get("A3_seed")
    if not a3:
        out.append('<p class="muted">未実施。</p>')
    else:
        by = defaultdict(dict)
        for g in rows_of(a3, "groups"):
            t, seed = g["condition"].split("_")
            by[(img(g["image"]), qname(g["prompt"]))][(t, seed)] = (vqa_text(g) if g["kind"] == "vqa" else grounding_text(g))
        rows, changed = [], {"t0.0": 0, "t0.7": 0}
        for k, d in by.items():
            r = list(k)
            for t in ("t0.0", "t0.7"):
                vals = [d.get((t, f"s{i}")) for i in range(1, 5)]
                diff = len(set(vals)) > 1
                changed[t] += diff
                r.append(f'<td class="{"chg" if diff else ""}">{esc(" / ".join(v or "—" for v in vals))}</td>')
            rows.append(r)
        out.append(f"<p>seed だけを変えると、temperature 0.7 では {changed['t0.7']}/{len(rows)} 組で回答が変わり、"
                   f"temperature 0.0 では {changed['t0.0']}/{len(rows)} 組だった。</p>")
        out.append(table(["画像", "質問 / 対象", "temperature 0.0（seed 1 / 2 / 3 / 4）", "temperature 0.7（seed 1 / 2 / 3 / 4）"], rows))
    a2 = S.get("A2_order")
    if a2:
        out.append('<h3 id="exp-a2">A2: 間に別の質問を挟んだとき（5 回）</h3>')
        out.append(matrix(a2, col="condition", ref="t0.7", col_label=lambda c: f"temperature {c[1:]}"))
        out.append(legend_note("temperature 0.7"))
    out.append(section_a4(S))
    a5 = S.get("A5_reppen")
    out.append('<h3 id="exp-a5">A5: temperature 0.0 での列挙の繰り返しと repetition_penalty</h3>')
    if not a5:
        out.append('<p class="muted">未実施。</p>')
    else:
        labels = {"t0.0_rp1.0": "基準（rp 1.0）", "t0.0_rp1.05": "repetition 1.05", "t0.0_rp1.1": "repetition 1.1",
                  "t0.0_pp0.5": "presence 0.5"}
        out.append(matrix(a5, col="condition", ref="t0.0_rp1.0", latency=True, cols=list(labels), col_label=labels.get))
        out.append(legend_note("基準（temperature 0.0、penalty なし）"))
    return "".join(out)


def section_a4(S: dict) -> str:
    out = ['<h3 id="exp-a4">A4: NIM 再起動直後の 1 巡目と 2 巡目（KV キャッシュ再利用・投機的デコーディング）</h3>']
    rows = []
    names = {"default": "既定（KV 再利用 ON・DFlash）", "kvoff": "KV キャッシュ再利用 OFF", "specoff": "投機的デコーディング OFF"}
    for label in ("default", "kvoff", "specoff"):
        s = S.get(f"A4_restart__{label}")
        if not s:
            rows.append([names[label], "未実施", "", "", "", ""])
            continue
        for cond in ("t0.0", "t0.7"):
            same, n, ious, gl = 0, 0, [], []
            for g in rows_of(s, "groups"):
                if g["condition"] != cond:
                    continue
                if g["kind"] == "vqa":
                    n += 1
                    same += int(g["distinct_norm"] == 1)
                else:
                    gl.append(g.get("latency_median"))
                    if g.get("repeat_iou_vs_first") is not None:
                        ious.append(g["repeat_iou_vs_first"])
            exact = sum(1 for i in ious if i >= 0.9999)
            lat = [x for x in gl if x is not None]
            rows.append([names[label], cond[1:], f"{same}/{n}", f"{exact}/{len(ious)}", num(mean(ious)),
                         num(statistics.median(lat) if lat else None)])
    out.append(table(["NIM 設定", "temperature", "VQA: 1・2 巡目の正規化値が同じ組", "Grounding: 1・2 巡目の座標が完全一致した組",
                      "Grounding: 2 巡目の IoU（1 巡目基準、平均）", "Grounding 秒（中央値）"], rows))
    return "".join(out)


def section_b(S: dict, findings: dict) -> str:
    out = ['<h2 id="exp-b">実験 B: プロンプト（H2）</h2><h3 id="exp-b1">B: VQA の質問形式（34 組 × 5 形式 × 3 回、temperature 0.0）</h3>']
    b = S.get("B_vqa_formats")
    if not b:
        out.append('<p class="muted">未実施。</p>')
    else:
        names = {"b1": "b1 自由回答（MVP2 の共通指示）", "b2": "b2 選択式", "b3": "b3 JSON（プロンプトで指示）",
                 "b3s": "b3s JSON（スキーマで強制）", "b4": "b4 選択式 + 根拠の指示"}
        agg = defaultdict(lambda: defaultdict(float))
        for g in rows_of(b, "groups"):
            a = agg[g["prompt_format"]]
            a["groups"] += 1
            a["n"] += g["n"]
            a["unable"] += g.get("unable", 0)
            a["parse"] += g.get("parse_error", 0)
            a["same"] += int(g.get("distinct_norm") == 1)
            a["lat"] += g.get("latency_median") or 0
        rows = [[names.get(f, f), num(a["unable"] / a["n"], "{:.1%}"), num(a["parse"] / a["n"], "{:.1%}"),
                 f'{int(a["same"])}/{int(a["groups"])}', num(a["lat"] / a["groups"], "{:.2f}")] for f, a in sorted(agg.items())]
        out.append(table(["形式", "回答不能率", "解析エラー率", "3 回とも同じ正規化値", "秒（組の中央値の平均）"], rows))
    out.extend(findings.get("b_extra", []))
    out.append('<h3 id="exp-b2">B: Grounding のテンプレート（temperature 0.0、3 回。箱の件数）</h3>')
    out.append('<p class="muted">g1 MVP2 / g2 1 物体 1 箱 / g3 実在の物体のみ・絵や路面標示を除く・なければ [] / g3s g3 + 空配列を許すスキーマ強制。'
               "[…removed] は背景補完（inpaint）で対象を消した入力。</p>")
    out.append(matrix(S.get("B_grounding"), col="prompt_format", ref="g1", cols=["g1", "g2", "g3", "g3s"],
                      row_key=lambda g: (img(g["image"]) + ("" if g["variant"] == "orig" else f' [{g["variant"]}]'),
                                         g["prompt"].split(".")[1]),
                      first_head=("画像 [加工]", "対象")))
    out.append(legend_note("g1"))
    return "".join(out)


def section_c(S: dict) -> str:
    out = ['<h2 id="exp-c">実験 C: 入力解像度・ROI（H3）</h2>']
    out.append('<h3 id="exp-c1">C: 入力解像度（手元で長辺を縮小、LANCZOS）</h3>')
    out.append(matrix(S.get("C_resolution"), ref="orig",
                      col_label=lambda c: {"orig": "元画像", "r1920": "長辺 1920", "r1280": "長辺 1280", "r640": "長辺 640"}.get(c, c)))
    out.append(legend_note("元画像"))
    out.append('<h3 id="exp-c2">C: NIM 側の縮小（リクエストの mm_processor_kwargs.size.longest_edge、画素数の上限）</h3>')
    out.append(matrix(S.get("C_server_resize"), col="condition", ref="t0.0",
                      col_label=lambda c: {"t0.0": "指定なし", "t0.0_max1.3MP": "約 130 万画素", "t0.0_max0.4MP": "約 40 万画素"}.get(c, c)))
    out.append('<h3 id="exp-c3">C: ROI の切り出し</h3>')
    roi = S.get("C_roi")
    if not roi:
        out.append('<p class="muted">未実施。</p>')
    else:
        groups = rows_of(roi, "groups")
        full = {(g["image"], g["prompt"]): g for g in groups if g["variant"] == "orig"}
        sens = {(r["image"], r["prompt"], r["variant"]): r.get("iou_to_reference_median") for r in rows_of(roi, "sensitivity")
                if r["kind"] == "grounding"}
        rows = []
        for g in groups:
            if g["variant"] == "orig":
                continue
            f = full.get((g["image"], g["prompt"]))
            rows.append([img(g["image"]), qname(g["prompt"]), cell(f, is_ref=True), g["variant"],
                         cell(g, f, sens.get((g["image"], g["prompt"], g["variant"])))])
        out.append(table(["画像", "質問 / 対象", "全体", "ROI", "ROI での回答"], rows))
        out.append('<p class="muted">Grounding の箱は元画像の座標に戻してから全体の箱と比べた（IoU）。</p>')
    return "".join(out)


def section_d(S: dict) -> str:
    out = ['<h2 id="exp-d">実験 D: Thinking（H4）</h2>']
    out.append('<h3 id="exp-d1">D: ネイティブの指定（chat_template_kwargs.enable_thinking）</h3>')
    out.append(matrix(S.get("D_thinking"), col="condition", ref="t0.0_off", latency=True,
                      col_label=lambda c: {"t0.0_off": "OFF", "t0.0_think": "ON（enable_thinking, budget 512）"}.get(c, c)))
    out.append(legend_note("OFF"))
    d, d2 = S.get("D_thinking"), S.get("D2_think_prompt")
    out.append('<h3 id="exp-d2">D2: プロンプトで &lt;think&gt;…&lt;/think&gt;&lt;answer&gt;…&lt;/answer&gt; を指示</h3>')
    if not (d and d2):
        out.append('<p class="muted">未実施。</p>')
    else:
        off = {(g["image"], g["prompt"].rsplit(".", 1)[0]): g for g in rows_of(d, "groups")
               if g["condition"] == "t0.0_off" and g["kind"] == "vqa"}
        rows, changed, ratios = [], 0, []
        for g in rows_of(d2, "groups"):
            o = off.get((g["image"], g["prompt"].rsplit(".", 1)[0]))
            c = cell(g, o)
            changed += 'class="chg"' in c
            if o and o.get("latency_median") and g.get("latency_median"):
                ratios.append(g["latency_median"] / o["latency_median"])
            rows.append([img(g["image"]), qname(g["prompt"]), cell(o, is_ref=True), c,
                         num(o.get("latency_median") if o else None, "{:.2f}"), num(g.get("latency_median"), "{:.2f}")])
        span = f"{min(ratios):.0f}〜{max(ratios):.0f} 倍" if ratios else "—"
        out.append(f"<p>{changed}/{len(rows)} 問で回答が変わった。応答時間は {span}。</p>")
        out.append(table(["画像", "質問", "OFF（b4）", "プロンプトで Thinking（b4t）", "OFF 秒", "Thinking 秒"], rows))
    return "".join(out)


def sens_charts(s: dict | None, x_of, x_label: str, kinds=("vqa", "grounding")) -> list[str]:
    """Charts from the sensitivity rows: VQA change rate and Grounding IoU against the original (<= 4 series each)."""
    if not s:
        return []
    vqa, gr, noise = defaultdict(list), defaultdict(list), []
    for r in rows_of(s, "sensitivity"):
        x = x_of(r["variant"])
        if x is None or r["kind"] not in kinds:
            continue
        name = f'{img(r["image"])}·{qname(r["prompt"])}'
        if r["kind"] == "vqa":
            vqa[name].append((x, r["change_rate"]))
            noise.append(r["noise_floor"])
        elif r.get("iou_to_reference_median") is not None:
            gr[name].append((x, r["iou_to_reference_median"]))
    out = []
    band = (0, max(noise)) if noise and max(noise) > 0 else None
    series = [(k, [(0.0, 0.0)] + v) for k, v in vqa.items()]
    for i in range(0, len(series), 4):
        out.append(line_chart(series[i:i + 4], x_label=x_label, y_label="VQA: 回答が変わった割合", band=band))
    gseries = [(k, [(0.0, 1.0)] + v) for k, v in gr.items()]
    for i in range(0, len(gseries), 4):
        out.append(line_chart(gseries[i:i + 4], x_label=x_label, y_label="Grounding: 元の箱との IoU"))
    return out


def grid(charts: list[str]) -> str:
    return '<div class="charts">' + "".join(f"<div>{c}</div>" for c in charts if c) + "</div>" if charts else ""


def section_e(S: dict, findings: dict) -> str:
    out = ['<h2 id="exp-e">実験 E: 画像劣化に対する感度（H5）</h2>']
    sigma = lambda v: float(v[4:]) if v.startswith("blur") else None  # noqa: E731
    out.append('<h3 id="exp-e1">E1: ガウスぼかし（VQA は E1、Grounding は g1 で再実施した E1b）</h3>')
    out.append(grid(sens_charts(S.get("E1_blur"), sigma, "ぼかし σ（px）", ("vqa",)) + sens_charts(S.get("E1b_blur_g1"), sigma, "ぼかし σ（px）")))
    out.append('<p class="muted">元画像を同じ条件で反復したときの回答のばらつきは 0（temperature 0.0）。'
               "したがって、ここでの変化は評価器自身のばらつきではなく、入力の違いによるもの。</p>")
    blur_label = lambda c: "元画像" if c == "orig" else f"σ {c[4:]}"  # noqa: E731
    out.append(matrix(S.get("E1_blur"), ref="orig", col_label=blur_label))
    out.append(matrix(S.get("E1b_blur_g1"), ref="orig", col_label=blur_label))
    out.append(legend_note("元画像"))
    out.append('<p class="muted">E1 の Grounding（g3）は元画像から速度標識・横断歩道に [] を返したため、Grounding の感度は E1b（g1）で見る。</p>')
    out.append('<h3 id="exp-e2">E2: 区画線・停止線のかすれ・消去</h3>')
    out.extend(findings.get("e2_note", []))
    out.append(matrix(S.get("E2_fade"), ref="orig", col_label=lambda c: c + " †" * c.startswith("center_")))
    out.append(legend_note("元画像（orig）"))
    out.append('<h3 id="exp-e3">E3: 速度標識の遮蔽（上から 10〜100%、黒・周囲色・背景補完）</h3>')
    occ = lambda v: float(v[3:].split("_")[0]) if v.startswith("occ") and v.endswith("_inpaint") else None  # noqa: E731
    out.append(grid(sens_charts(S.get("E3_occlusion"), occ, "遮蔽率（%、背景補完）")))
    out.append(matrix(S.get("E3_occlusion"), ref="orig"))
    out.append(legend_note("元画像（orig）"))
    out.append('<h3 id="exp-e5">E5: 色の変化</h3>')
    out.append(matrix(S.get("E5_color"), ref="orig", col_label=lambda c: {"orig": "元画像", "lamps_green": "点灯部を緑に",
                                                                           "edge_yellow": "左端線を黄色に", "sat0": "白黒"}.get(c, c)))
    out.append('<h3 id="exp-e6">E6: 対照（見た目の意味を変えない加工）</h3>')
    out.append(matrix(S.get("E6_controls"), ref="orig"))
    out.append(legend_note("元画像（orig）"))
    return "".join(out)


def pr_by_target(s: dict | None, prefix: str) -> dict[str, dict]:
    acc = defaultdict(lambda: defaultdict(int))
    for g in rows_of(s, "groups"):
        if g["kind"] != "grounding" or g.get("tp") is None or not g["prompt"].startswith(prefix):
            continue
        a = acc[g["prompt"]]
        for k in ("tp", "fp", "fn"):
            a[k] += g[k]
        a["truncated"] += g.get("truncated") or 0
        if g.get("gt_count") == 0:
            a["absent"] += 1
            a["absent_nonempty"] += int(any(c for c in g.get("counts", []) if c))
    return {p: dict(a, precision=a["tp"] / (a["tp"] + a["fp"]) if a["tp"] + a["fp"] else None,
                    recall=a["tp"] / (a["tp"] + a["fn"]) if a["tp"] + a["fn"] else None) for p, a in acc.items()}


def section_v(S: dict, findings: dict) -> str:
    out = ['<h2 id="exp-v">未使用画像（COCO 16 枚）と RT-DETRv2-L の比較（H6）</h2>']
    v, f = S.get("V_coco"), S.get("F_rtdetr__V_coco")
    if not v:
        return out[0] + '<p class="muted">未実施。</p>'
    cos, rt = pr_by_target(v, "g."), pr_by_target(f, "rtdetr.")
    targets = [("car", "車"), ("person", "人物"), ("traffic_light", "信号機")]
    series = [("Cosmos g1", lambda t: cos.get(f"g.{t}.g1")), ("Cosmos g3", lambda t: cos.get(f"g.{t}.g3")),
              ("RT-DETRv2-L", lambda t: rt.get(f"rtdetr.{t}"))]
    charts = [bar_chart([(jp, [(n, (fn(t) or {}).get(metric)) for n, fn in series]) for t, jp in targets], y_label=label)
              for metric, label in (("precision", "Precision（IoU ≥ 0.5）"), ("recall", "Recall（IoU ≥ 0.5）"))]
    out.append(grid(charts))
    rows = []

    def row(jp, name, a):
        rows.append([jp, name, num(a.get("precision"), "{:.2f}"), num(a.get("recall"), "{:.2f}"), num(a["tp"], "{}"),
                     num(a["fp"], "{}"), num(a["fn"], "{}"), num(a["truncated"], "{}"), f'{a.get("absent_nonempty", 0)}/{a.get("absent", 0)}'])
    for t, jp in targets + [("vehicle", "車両（車・バス・トラック・二輪）"), ("two_wheeler", "二輪車")]:
        for n, fn in series:
            if fn(t):
                row(jp, n, fn(t))
    out.append(table(["対象", "モデル", "Precision", "Recall", "TP", "FP", "FN", "打ち切り（採点から除外）",
                      "注釈 0 件の画像で箱を返した / 注釈 0 件の画像"], rows))
    acc = defaultdict(lambda: [0, 0])
    for g in rows_of(v, "groups"):
        if g["kind"] == "vqa" and g.get("accuracy_all") is not None:
            acc[qname(g["prompt"])][0] += round(g["accuracy_all"] * g["n"])
            acc[qname(g["prompt"])][1] += g["n"]
    if acc:
        out.append("<p>VQA（写っているかどうか、b4 形式）の COCO 注釈との一致: " + "、".join(
            f"{esc(k)} {a}/{n}" for k, (a, n) in sorted(acc.items())) + "（16 枚 × 3 回）。</p>")
    out.append('<p class="muted">Cosmos は 3 回、RT-DETRv2-L は 2 回の反復の合計（RT-DETRv2-L は CPU・信頼度 0.5 以上で、2 回は完全に同じ出力）。'
               "打ち切りの応答は採点から除外した。画像は群衆領域（iscrowd）の注釈がないものを選んだが、遠くの小さい人物などに注釈がないことがあり、"
               "FP にはその分が含まれうる（両モデル共通）。</p>")
    out.extend(findings.get("v_section", []))
    return "".join(out)


def section_failures(evidence: Path, findings: dict) -> str:
    out = ['<h2 id="failures">失敗事例</h2>']
    p = evidence / "cases" / "cases.json"
    if not p.exists():
        return out[0] + '<p class="muted">（未生成）</p>'
    out.append('<p class="muted">モデルに送った入力そのもの（実験設定から再生成し、記録の SHA-256 と一致することを確認）に、'
               "その応答の箱をマゼンタで描いた（temperature 0.0、反復 1 回目）。白枠は拡大図の範囲。"
               "「候補」は Claude の目視による読み取りで、人の確認前。</p>")
    figs = []
    for c in json.loads(p.read_text(encoding="utf-8")):
        ans = c["normalized"] if c["normalized"] is not None else (f'{c["boxes"]} 件の箱' if c["boxes"] else c["answer"][:80])
        figs.append(f'<figure><img loading="lazy" src="cases/{esc(c["name"])}.jpg" alt="{esc(c["title"])}">'
                    f'<figcaption><b>{esc(c["title"])}</b><br>{esc(c["experiment"])} · {esc(img(c["image"]))} · {esc(c["variant"])} · '
                    f'<code>{esc(c["prompt"])}</code> → <b>{esc(ans)}</b><br>{esc(c["note"])}</figcaption></figure>')
    out.append('<div class="grid2">' + "".join(figs) + "</div>")
    out.extend(findings.get("failures", []))
    return "".join(out)


def build(evidence: Path, out_dir: Path) -> Path:
    S = load(evidence)
    fp = evidence / "findings.yaml"
    findings = yaml.safe_load(fp.read_text(encoding="utf-8")) if fp.exists() else {}
    out_dir.mkdir(parents=True, exist_ok=True)
    P = [f"""<header><div class="muted">MVP2.1 技術検証レポート · 個人 AWS（g6e.xlarge・L40S）· ブランチ feature/mvp2.1-evaluator-validation</div>
<h1>Cosmos 3 Nano Reasoner の評価器としての妥当性（MVP2.1）</h1>
<p>NuRec の品質評価器として、Cosmos 3 Nano Reasoner をどの条件で、どの評価対象に使えるかを調べた。推論パラメータ・プロンプト・入力解像度・
推論方式を変えた比較、画像を劣化させたときの感度分析、公開アノテーションのある未使用画像での確認、RT-DETRv2-L との比較を行った。
表とグラフの数値はすべて <code>docs/mvp2.1/evidence/</code> の集計ファイルから生成した（<code>python -m cosmos_mvp.exp.report</code>）。</p>
<div class="note">探索的な結果である。設定探索に使った画像は 5 枚、未使用画像は COCO 16 枚。反復回数は独立した画像数ではない。
正答率・Precision・Recall は公開アノテーション（COCO）に対してだけ計算した。Claude の目視による正解候補は人の確認前なので採点に使っていない。
考察は <a href="../results.md">results.md</a>、推奨設定は <a href="../recommendation.md">recommendation.md</a>。</div></header>"""]
    if findings.get("kpis"):
        P.append('<div class="kpis">' + "".join(f'<div class="kpi"><b>{esc(k["value"])}</b><span>{esc(k["label"])}</span></div>'
                                                for k in findings["kpis"]) + "</div>")
    P.append('<nav class="toc">' + "".join(f'<a href="#{a}">{esc(b)}</a>' for a, b in [
        ("summary", "Executive Summary"), ("verdicts", "仮説の判定"), ("method", "実験方法"), ("exp-a", "A 再現性・推論パラメータ"),
        ("exp-b", "B プロンプト"), ("exp-c", "C 解像度・ROI"), ("exp-d", "D Thinking"), ("exp-e", "E 劣化感度"),
        ("exp-v", "COCO と RT-DETRv2-L の比較"), ("failures", "失敗事例"), ("todo", "残課題")]) + "</nav>")
    P.append('<h2 id="summary">Executive Summary</h2>' + "".join(f"<p>{x}</p>" for x in findings.get("summary", ["（未記入）"])))
    vrows = [[v["id"], f'<td><span class="v-{v["verdict"]}">{esc(VERDICT[v["verdict"]])}</span></td>', v["evidence"]]
             for v in findings.get("verdicts", [])]
    P.append('<h2 id="verdicts">仮説の判定</h2>' + table(["仮説", "判定", "根拠（実測）"], vrows))
    P.append('<h2 id="method">実験方法</h2>' + "".join(f"<p>{x}</p>" for x in findings.get("method", [])))
    P.append(section_a(S))
    P.append(section_b(S, findings))
    P.append(section_c(S))
    P.append(section_d(S))
    P.append(section_e(S, findings))
    P.append(section_v(S, findings))
    P.append(section_failures(evidence, findings))
    P.append('<h2 id="todo">残課題</h2><ul>' + "".join(f"<li>{x}</li>" for x in findings.get("todo", [])) + "</ul>")
    P.append('<footer>生成: <code>python -m cosmos_mvp.exp.report</code> · 元データ: <code>docs/mvp2.1/evidence/summary_*.json</code>'
             '（<code>python -m cosmos_mvp.exp analyze</code>）· 事例画像の出典とライセンス: <a href="cases/ATTRIBUTION.md">cases/ATTRIBUTION.md</a></footer>')
    if (evidence / "cases").is_dir():
        shutil.copytree(evidence / "cases", out_dir / "cases", dirs_exist_ok=True)
    page = ("<!doctype html>\n<html lang='ja'>\n<head>\n<meta charset='utf-8'>\n<meta name='viewport' content='width=device-width,initial-scale=1'>\n"
            f"<title>MVP2.1 評価器検証</title>\n<style>{CSS}</style>\n</head>\n<body>\n<div class='wrap'>\n"
            + "\n".join(P) + "\n</div>\n</body>\n</html>\n")
    (out_dir / "index.html").write_text(page, encoding="utf-8")
    return out_dir / "index.html"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m cosmos_mvp.exp.report")
    ap.add_argument("--evidence", type=Path, default=ROOT / "docs" / "mvp2.1" / "evidence")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "mvp2.1" / "report")
    a = ap.parse_args(argv)
    print(build(a.evidence, a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
