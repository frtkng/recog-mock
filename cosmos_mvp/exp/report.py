"""MVP2.1 HTML report (docs/mvp2.1/report/index.html) from the analysed experiment results.

  python -m cosmos_mvp.exp.report [--evidence docs/mvp2.1/evidence] [--out docs/mvp2.1/report]

Inputs (evidence/): summary_<experiment>.json (python -m cosmos_mvp.exp analyze), the
hand-written findings (findings.yaml: executive summary, hypothesis verdicts, recommended
settings text), failure-case images (cases/*.jpg + cases.yaml). Every number in the charts
comes from the summary files. Missing experiments are shown as not run.
"""

from __future__ import annotations

import argparse
import html
import json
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
--good:#0a7a2a;--bad:#c62828;--warn:#9a6700;color-scheme:light}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#16181b;--fg:#ececec;--muted:#a0a0a0;--line:#33373d;
--panel:#1f2226;--accent:#fb923c;--band:rgba(51,140,237,.18);--good:#4ade80;--bad:#f87171;--warn:#e3b341;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#16181b;--fg:#ececec;--muted:#a0a0a0;--line:#33373d;--panel:#1f2226;--accent:#fb923c;
--band:rgba(51,140,237,.18);--good:#4ade80;--bad:#f87171;--warn:#e3b341;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.65 system-ui,-apple-system,"Segoe UI","Hiragino Sans","Noto Sans JP",Meiryo,sans-serif}
.wrap{max-width:1120px;margin:0 auto;padding:24px 16px 64px}header{border-bottom:1px solid var(--line);padding-bottom:14px}
h1{font-size:1.6rem;margin:.2em 0}h2{font-size:1.25rem;margin:2.2em 0 .6em;padding-top:.6em;border-top:1px solid var(--line)}
h3{font-size:1.05rem;margin:1.6em 0 .4em}p{margin:.5em 0}.muted{color:var(--muted)}
code{font-size:.88em;background:var(--panel);padding:.05em .35em;border-radius:4px;overflow-wrap:anywhere}
nav.toc{background:var(--panel);border-radius:10px;padding:10px 16px;margin:14px 0;columns:2;column-gap:28px;font-size:.92rem}
nav.toc a{display:block;color:var(--fg);text-decoration:none}@media (max-width:640px){nav.toc{columns:1}}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:14px 0}
.kpi{background:var(--panel);border-radius:10px;padding:10px 14px}.kpi b{display:block;font-size:1.35rem}.kpi span{color:var(--muted);font-size:.85rem}
.tw{overflow-x:auto;margin:.6em 0}table{border-collapse:collapse;width:100%;font-size:.86rem}
th,td{border-bottom:1px solid var(--line);padding:5px 8px;text-align:left;vertical-align:top}
th{background:var(--panel);font-weight:600;white-space:nowrap}td.num{text-align:right;white-space:nowrap}td.ans{min-width:12em;white-space:pre-line}
.note{border-left:4px solid var(--accent);background:var(--panel);padding:8px 12px;border-radius:0 8px 8px 0;margin:.8em 0}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
figure{margin:.6em 0}figure img{width:100%;height:auto;border:1px solid var(--line);border-radius:8px}figcaption{font-size:.85rem;color:var(--muted)}
.v-sup{color:var(--good);font-weight:700}.v-not{color:var(--bad);font-weight:700}.v-und{color:var(--warn);font-weight:700}
footer{margin-top:48px;color:var(--muted);font-size:.85rem;border-top:1px solid var(--line);padding-top:10px}
""" + CHART_CSS


def esc(x) -> str:
    return html.escape("" if x is None else str(x))


def table(head, rows) -> str:
    return ('<div class="tw"><table><thead><tr>' + "".join(f"<th>{esc(h)}</th>" for h in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(c if str(c).startswith("<td") else f"<td>{esc(c)}</td>" for c in r) + "</tr>"
                      for r in rows) + "</tbody></table></div>")


def num(v, fmt="{:.3f}") -> str:
    return f'<td class="num">{"" if v is None else (fmt.format(v) if isinstance(v, float) else v)}</td>'


def load(evidence: Path) -> dict[str, dict]:
    out = {}
    for p in sorted(evidence.glob("summary_*.json")):
        out[p.stem[len("summary_"):]] = json.loads(p.read_text(encoding="utf-8"))
    return out


def rows_of(s: dict, key: str) -> list[dict]:
    return s.get(key, []) if s else []


def mean(vals) -> float | None:
    vals = [v for v in vals if v is not None]
    return round(statistics.mean(vals), 4) if vals else None


# ---------------------------------------------------------------- sections
def section_a(S: dict) -> str:
    out = ['<h2 id="exp-a">実験 A: 再現性と推論パラメータ（H1）</h2>']
    a1 = S.get("A1_temperature")
    if not a1:
        return out[0] + '<p class="muted">未実施。</p>'
    bc = rows_of(a1, "by_condition")
    temps = sorted({float(r["condition"][1:]) for r in bc})
    vq = {float(r["condition"][1:]): r for r in bc if r["kind"] == "vqa"}
    gr = {float(r["condition"][1:]): r for r in bc if r["kind"] == "grounding"}
    out.append(line_chart([
        ("VQA 正規化一致（最頻値の割合）", [(t, vq[t]["norm_mode_share_mean"]) for t in temps if t in vq]),
        ("VQA 文字列一致", [(t, vq[t]["exact_mode_share_mean"]) for t in temps if t in vq]),
        ("Grounding 反復 IoU（1 回目基準）", [(t, gr[t].get("repeat_iou_vs_first_mean")) for t in temps if t in gr]),
        ("Grounding 反復 IoU（2〜5 回目同士）", [(t, gr[t].get("repeat_iou_among_later_mean")) for t in temps if t in gr]),
    ], x_label="temperature", y_label="一致の度合い（1 = 5 回とも同じ）", x_ticks=temps))
    rows = []
    for t in temps:
        v, g = vq.get(t, {}), gr.get(t, {})
        rows.append([f"{t:g}", num(v.get("norm_mode_share_mean")), num(v.get("exact_mode_share_mean")),
                     f'{v.get("all_repeats_same_norm", "")}/{v.get("groups", "")}', num(v.get("unable_rate")),
                     num(g.get("repeat_iou_vs_first_mean")), num(g.get("repeat_iou_among_later_mean")),
                     f'{g.get("count_varies", "")}/{g.get("groups", "")}', num(g.get("truncated"), "{}"),
                     num(v.get("latency_median")), num(g.get("latency_median"))])
    out.append(table(["temperature", "VQA 正規化一致", "VQA 文字列一致", "5 回とも同じ（VQA 組）", "回答不能率",
                      "Grounding IoU(1 回目基準)", "IoU(2〜5 回目)", "件数が揺れた組", "打ち切り", "VQA 秒", "Grounding 秒"], rows))
    # first-vs-rest
    fr = []
    for g in rows_of(a1, "groups"):
        if g["kind"] == "vqa" and g.get("first_matches_mode_of_rest") is not None:
            fr.append((g["condition"], g["first_matches_mode_of_rest"]))
    agg = defaultdict(list)
    for c, v in fr:
        agg[c].append(v)
    out.append("<p>1 回目の回答が 2〜5 回目の最頻値と同じだった VQA の組: " + ", ".join(
        f"{c}: {sum(v)}/{len(v)}" for c, v in sorted(agg.items())) + "</p>")
    a2, a3 = S.get("A2_order"), S.get("A3_seed")
    rows = []
    for name, s in (("A2 間に別の質問（interleaved）", a2), ("A3 seed 変更", a3)):
        for r in rows_of(s, "by_condition"):
            rows.append([name, r["condition"], r["kind"], num(r.get("norm_mode_share_mean")),
                         num(r.get("repeat_iou_vs_first_mean")), num(r.get("repeat_iou_among_later_mean")),
                         f'{r.get("count_varies", r.get("all_repeats_same_norm", ""))}', num(r.get("truncated"), "{}")])
    if rows:
        out.append(table(["実験", "条件", "種類", "VQA 正規化一致", "IoU(1 回目基準)", "IoU(2 回目以降)",
                          "件数が揺れた組 / 全回同じ組", "打ち切り"], rows))
    return "".join(out)


def section_a4(S: dict) -> str:
    out = ['<h3 id="exp-a4">A4: NIM 再起動直後の 1 巡目と 2 巡目（KV キャッシュ再利用・投機的デコーディング）</h3>']
    rows = []
    for label in ("default", "kvoff", "specoff"):
        s = S.get(f"A4_restart__{label}")
        if not s:
            rows.append([label, "未実施", "", "", ""])
            continue
        for cond in ("t0.0", "t0.7"):
            same, n, ious = 0, 0, []
            for g in rows_of(s, "groups"):
                if g["condition"] != cond:
                    continue
                if g["kind"] == "vqa":
                    n += 1
                    same += int(g["distinct_norm"] == 1)
                elif g.get("repeat_iou_vs_first") is not None:
                    ious.append(g["repeat_iou_vs_first"])
            rows.append([label, cond, f"{same}/{n}", num(mean(ious)), ""])
    out.append(table(["NIM 設定", "temperature", "VQA: 1 巡目と 2 巡目の正規化値が同じ組", "Grounding: 2 巡目の 1 巡目に対する IoU", ""], rows))
    return "".join(out)


def section_generic(S: dict, exp: str, title: str, note: str = "") -> str:
    s = S.get(exp)
    out = [f'<h3 id="{exp}">{esc(title)}</h3>']
    if not s:
        return out[0] + '<p class="muted">未実施。</p>'
    if note:
        out.append(f'<p class="muted">{note}</p>')
    rows = []
    for r in rows_of(s, "by_condition"):
        rows.append([r["condition"], r["kind"], num(r["groups"], "{}"), num(r["requests"], "{}"),
                     num(r.get("norm_mode_share_mean")), num(r.get("unable_rate")), num(r.get("parse_error_rate")),
                     num(r.get("repeat_iou_vs_first_mean")), num(r.get("precision")), num(r.get("recall")),
                     num(r.get("truncated"), "{}"), num(r.get("latency_median"))])
    out.append(table(["条件", "種類", "組", "件数", "正規化一致", "回答不能率", "解析エラー率", "反復 IoU",
                      "Precision", "Recall", "打ち切り", "秒(中央値)"], rows))
    return "".join(out)


def section_sensitivity(S: dict, exp: str, title: str, x_of=None, x_label="", note="") -> str:
    s = S.get(exp)
    out = [f'<h3 id="{exp}">{esc(title)}</h3>']
    if not s:
        return out[0] + '<p class="muted">未実施。</p>'
    if note:
        out.append(f'<p class="muted">{note}</p>')
    sens = rows_of(s, "sensitivity")
    if x_of:
        by_prompt = defaultdict(list)
        noise = []
        for r in sens:
            x = x_of(r["variant"])
            if x is None:
                continue
            if r["kind"] == "vqa":
                by_prompt[f'{r["image"][:8]}:{r["prompt"]}'].append((x, r["change_rate"]))
                noise.append(r["noise_floor"])
            else:
                by_prompt[f'{r["image"][:8]}:{r["prompt"]} IoU'].append((x, r.get("iou_to_reference_median")))
        series = [(k, [(0.0, 0.0 if "IoU" not in k else 1.0)] + v) for k, v in by_prompt.items()]
        out.append(line_chart(series[:6], x_label=x_label, y_label="VQA: 元画像の回答から変わった割合 / Grounding: 元との IoU",
                              band=(0, max(noise)) if noise else None))
        if len(series) > 6:
            out.append(line_chart(series[6:12], x_label=x_label, y_label="同上（続き）", band=(0, max(noise)) if noise else None))
        out.append('<p class="muted">帯（薄い青）は、元画像を同じ条件で反復したときの回答のばらつき（1 − 最頻値の割合）の最大値。'
                   "これを超える変化だけが、評価器自身のばらつきと区別できる変化。</p>")
    rows = []
    for r in sens:
        if r["kind"] == "vqa":
            rows.append([r["image"], r["prompt"], r["variant"], num(r["change_rate"]), num(r["noise_floor"]),
                         esc(r.get("reference_mode")), esc(r.get("variant_mode")), num(r.get("variant_unable"), "{}"), ""])
        else:
            rows.append([r["image"], r["prompt"], r["variant"], "", num(r.get("reference_repeat_iou")), "", "",
                         "", f'IoU {r.get("iou_to_reference_median")} 件数 {r.get("counts")} (元 {r.get("reference_counts")})'])
    out.append(table(["画像", "質問 / 対象", "加工", "変化率", "元の反復ばらつき / 反復 IoU", "元の最頻値", "加工後の最頻値",
                      "回答不能", "Grounding"], rows))
    return "".join(out)


def build(evidence: Path, out_dir: Path) -> Path:
    S = load(evidence)
    findings = yaml.safe_load((evidence / "findings.yaml").read_text(encoding="utf-8")) if (evidence / "findings.yaml").exists() else {}
    out_dir.mkdir(parents=True, exist_ok=True)
    P = [f"""<header><div class="muted">MVP2.1 技術検証レポート · 個人 AWS（g6e.xlarge・L40S）· ブランチ feature/mvp2.1-evaluator-validation</div>
<h1>Cosmos 3 Nano Reasoner の評価器としての妥当性（MVP2.1）</h1>
<p>NuRec の品質評価器として、どの条件で、どの評価対象に Cosmos 3 Nano Reasoner を使えるかを、推論パラメータ・プロンプト・入力解像度・
推論方式・画像劣化の感度分析と、公開アノテーションのある未使用画像での確認、RT-DETRv2-L との比較で調べた。
数値はすべて <code>docs/mvp2.1/evidence/</code> の集計ファイルから生成した（<code>python -m cosmos_mvp.exp.report</code>）。</p>
<div class="note">探索的な結果である。設定探索に使った画像は 5 枚、未使用画像は COCO 16 枚。反復回数は独立した画像数ではない。
正答率は公開アノテーション（COCO）と人が確認した正解だけで計算し、Claude の目視による候補は採点に使っていない。
考察は <a href="../results.md">results.md</a>、推奨設定は <a href="../recommendation.md">recommendation.md</a>。</div></header>"""]
    if findings.get("kpis"):
        P.append('<div class="kpis">' + "".join(f'<div class="kpi"><b>{esc(k["value"])}</b><span>{esc(k["label"])}</span></div>'
                                                for k in findings["kpis"]) + "</div>")
    P.append('<nav class="toc">' + "".join(f'<a href="#{a}">{esc(b)}</a>' for a, b in [
        ("summary", "Executive Summary"), ("method", "実験方法"), ("exp-a", "A 再現性・推論パラメータ"),
        ("exp-b", "B プロンプト"), ("exp-c", "C 解像度・ROI"), ("exp-d", "D Thinking"), ("exp-e", "E 劣化感度"),
        ("exp-v", "V 未使用画像（COCO）と F RT-DETR 比較"), ("failures", "失敗事例"), ("verdicts", "仮説の判定"),
        ("todo", "残課題")]) + "</nav>")
    P.append('<h2 id="summary">Executive Summary</h2>' + "".join(f"<p>{x}</p>" for x in findings.get("summary", ["（未記入）"])))
    P.append('<h2 id="method">実験方法</h2>' + "".join(f"<p>{x}</p>" for x in findings.get("method", [])))
    P.append(section_a(S) + section_a4(S))
    P.append('<h2 id="exp-b">実験 B: プロンプト（H2）</h2>' + section_generic(S, "B_vqa_formats", "B: VQA の質問形式",
             "b1 自由回答 / b2 選択式 / b3 JSON（プロンプトで指示）/ b3s JSON（スキーマで強制）/ b4 根拠限定の選択式。temperature 0.0。")
             + "".join(findings.get("b_extra", [])) + section_generic(S, "B_grounding", "B: Grounding のプロンプト",
             "g1 MVP2 / g2 1 物体 1 箱 / g3 + 絵・広告・路面標示を除く / g3s + 空配列を許すスキーマ強制。"))
    P.append('<h2 id="exp-c">実験 C: 入力解像度・ROI（H3）</h2>'
             + section_generic(S, "C_server_resize", "C: リクエストでの画像サイズ指定（mm_processor_kwargs）")
             + section_sensitivity(S, "C_resolution", "C: 入力解像度（長辺）", lambda v: {"r1920": 1920, "r1280": 1280, "r640": 640}.get(v),
                                   "長辺 px（元画像は 0 として扱わず、元画像との比較）")
             + section_sensitivity(S, "C_roi", "C: ROI の切り出し"))
    P.append('<h2 id="exp-d">実験 D: Thinking（H4）</h2>' + section_generic(S, "D_thinking", "D: Thinking OFF / ON"))
    P.append('<h2 id="exp-e">実験 E: 画像劣化に対する感度（H5）</h2>'
             + section_sensitivity(S, "E1_blur", "E1: ガウスぼかし", lambda v: float(v[4:]) if v.startswith("blur") else None, "σ（px）")
             + section_sensitivity(S, "E2_fade", "E2: 区画線・停止線のかすれ")
             + section_sensitivity(S, "E3_occlusion", "E3: 速度標識の遮蔽")
             + section_sensitivity(S, "E5_color", "E5: 色の変化")
             + section_sensitivity(S, "E6_controls", "E6: 対照（見た目を変えない加工）"))
    P.append('<h2 id="exp-v">未使用画像（COCO 16 枚）と RT-DETRv2-L の比較（H6）</h2>' + "".join(findings.get("v_section", [])))
    P.append('<h2 id="failures">失敗事例</h2>' + "".join(findings.get("failures", [])))
    vrows = [[v["id"], f'<td><span class="v-{v["verdict"]}">{esc({"sup": "支持", "not": "支持されない", "und": "判断できない"}[v["verdict"]])}</span></td>',
              esc(v["evidence"])] for v in findings.get("verdicts", [])]
    P.append('<h2 id="verdicts">仮説の判定</h2>' + table(["仮説", "判定", "根拠（実測）"], vrows))
    P.append('<h2 id="todo">残課題</h2><ul>' + "".join(f"<li>{x}</li>" for x in findings.get("todo", [])) + "</ul>")
    P.append('<footer>生成: <code>python -m cosmos_mvp.exp.report</code> · 元データ: <code>docs/mvp2.1/evidence/summary_*.json</code>'
             '（<code>python -m cosmos_mvp.exp analyze</code>）</footer>')
    if (evidence / "cases").is_dir():
        shutil.copytree(evidence / "cases", out_dir / "cases", dirs_exist_ok=True)
    page = ("<!doctype html>\n<html lang='ja'>\n<head>\n<meta charset='utf-8'>\n<meta name='viewport' content='width=device-width,initial-scale=1'>\n"
            f"<title>MVP2.1 評価器妥当性レポート</title>\n<style>{CSS}</style>\n</head>\n<body>\n<div class='wrap'>\n"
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
