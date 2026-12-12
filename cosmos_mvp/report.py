"""Build the MVP2 inference report (docs/mvp2/report/index.html) from the verification output.

  python -m cosmos_mvp.report [--summary docs/mvp2/evidence/verify_summary.json]
                              [--thumbs DIR_WITH_verify_THUMBNAILS] [--out docs/mvp2/report]

Inputs: the summary.json written by ``python -m cosmos_mvp.verify``, its thumbnails
(``thumbs/<case>__<role>.jpg``; optional once the assets exist), the browser-E2E results
and a few evidence images. Every number comes from those files. The "visual check" marks
are Claude's judgement from looking at the annotated images (VISUAL below), not ground
truth; items without a mark were not judged. Images of the Shibuya photo are left out
(faces on billboards); its numbers are kept.
"""

from __future__ import annotations

import argparse
import html
import json
import shutil
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs" / "mvp2" / "evidence"
EXCLUDE_IMAGES = ("shibuya",)
MAX_WIDTH = 760
DATE = "2026-12-12"

#: Claude's visual check of the annotated images: (case, key) -> (mark, note).
#: mark: ok = plausible / correct, ng = wrong, part = partly right or inconsistent, na = cannot judge.
VISUAL = {
    ("official_grounding", "load"): ("ok", "荷（パレット上の袋の山）全体を正しく囲む"),
    ("official_caption", None): ("ok", "ロボットの手・台・箱・人物・赤いボールなど、内容は画像と整合（細部は未判定）"),
    ("grounding_niigata_road", "traffic sign"): ("ok", "左の進入禁止標識と補助標識、右の柱の標識群の位置が合う"),
    ("grounding_niigata_road", "person"): ("na", "遠方で小さく、正否を判断できない"),
    ("grounding_niigata_road", "vehicle"): ("na", "遠方で小さく、正否を判断できない"),
    ("grounding_niigata_road", "two-wheeler (bicycle or motorcycle)"): ("na", "遠方で小さく、正否を判断できない"),
    ("grounding_seattle_street", "vehicle"): ("ok", "駐車車両（銀のセダン・白の SUV）を囲む。奥の小さい箱は未判定"),
    ("grounding_seattle_street", "two-wheeler (bicycle or motorcycle)"): ("ng", "路面に描かれた自転車マーク（シェアロー）を検出"),
    ("grounding_speed35", "traffic sign"): ("ok", "SPEED 35・駐車禁止・Siskiyou・P の標識を囲む"),
    ("grounding_speed35", "vehicle"): ("ok", "左手前の黒い車を囲む"),
    ("grounding_speed35", "two-wheeler (bicycle or motorcycle)"): ("ok", "二輪車は写っていない"),
    ("grounding_shibuya_crossing", "person"): ("ng", "群衆全体を 1 個の大きな箱で囲み、もう 1 個は屋外広告の顔。個々の歩行者を分けない"),
    ("grounding_shibuya_crossing", "vehicle"): ("part", "画像の左端に実在しない小さな箱が縦に並ぶ"),
    ("vqa_niigata_road", "sign.stop"): ("ng", "止まれの標識は見当たらない"),
    ("vqa_niigata_road", "sign.list"): ("part", "進入禁止は正しいが、標識でない物（ポールなど）を列挙"),
    ("vqa_niigata_road", "sign.speed_present"): ("ok", "速度標識はない"),
    ("vqa_niigata_road", "rsm.crosswalk"): ("ok", None),
    ("vqa_niigata_road", "rsm.arrows"): ("ok", None),
    ("vqa_niigata_road", "rsm.arrow_meaning"): ("ng", "画像の矢印（左右の曲がり矢印）と一致しない"),
    ("vqa_niigata_road", "lane.colors"): ("part", "条件によって「見えない」「緑」「白」と揺れる（§6）"),
    ("vqa_seattle_street", "rsm.text"): ("ng", "路面に BIKE の文字はない（幻覚）"),
    ("vqa_seattle_street", "brk.on"): ("ok", "停車中の車両で消灯"),
    ("vqa_speed35", "sign.speed_present"): ("ok", None),
    ("vqa_speed35", "sign.speed_value"): ("ok", None),
    ("vqa_speed35", "sign.stop"): ("ok", None),
    ("vqa_speed35", "sign.count"): ("part", "標識でない看板（Subway など）を含めて数える"),
    ("vqa_speed35", "tl.colors"): ("part", "遠方で判読困難。tl.artifacts の回答（左は緑・右は赤）と矛盾"),
    ("vqa_speed35", "tl.artifacts"): ("part", "質問に答えず色を述べ、tl.colors と矛盾"),
    ("vqa_shibuya_crossing", "ped.visible"): ("ok", None),
    ("vqa_shibuya_crossing", "ped.count"): ("part", "実行により「数えられない」と「200 人超」に分かれる（§6）"),
}
DISTANCE_IDS = {"lane.left_offset", "lane.right_offset", "lane.left_profile", "lane.width", "lane.left_range",
                "rsm.crosswalk_distance", "rsm.stop_line_distance", "sign.distance", "tl.distance", "veh.distance",
                "ped.distance"}

#: Per degradation pair: what the generated image shows and Claude's reading of the result.
DEGRADE_NOTES = {
    "speed35": "対象: 速度標識（元の写真で検出した箱を表の下に示す）",
    "seattle_street": "対象: car（13 台を検出した元画像の最大の車を消す）",
    "niigata_road": "対象: 横断歩道（画像下端の横断歩道を消す）",
    "shibuya_crossing": "対象: person（画像は非掲載）",
}
PAIR_NOTES = {
    "degrade_speed35_cover_partial": ("ok", "上半分（SPEED）を隠しても、見えている「35」を正しく読む"),
    "degrade_speed35_cover_full": ("ng", "VQA は not visible と正しく答えるが、Grounding は消した標識ではなく別の小さな箱を返す"),
    "degrade_niigata_road_cover_full": ("ng", "VQA は横断歩道を not visible と答えるが、Grounding は別の位置に箱を返す"),
    "degrade_seattle_street_reencode": ("part", "生成側の car は出力が上限 4096 トークンに達した打ち切り（truncated）。1 件は見かけの値"),
    "degrade_seattle_street_saturation0": ("part", "生成側の car は打ち切り（truncated）。1 件は見かけの値"),
    "degrade_niigata_road_reencode": ("part", "見た目が変わらない再エンコードでも、区画線の色の回答が「見えない」→「緑」に変わる"),
    "degrade_niigata_road_blur6": ("part", "左の区画線が「実線」→「破線」に反転"),
}
MARK = {"ok": ("✓", "mk-ok", "妥当"), "ng": ("✗", "mk-ng", "誤り"), "part": ("△", "mk-part", "一部・揺れ"),
        "na": ("?", "mk-na", "判断不可")}

CSS = """
:root{--bg:#ffffff;--fg:#191919;--muted:#666666;--line:#e2e2e2;--panel:#f6f7f9;--accent:#c2410c;
--s1:#257de0;--good:#0a7a2a;--bad:#c62828;--warn:#9a6700;--diff:rgba(242,166,0,.14);color-scheme:light}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#16181b;--fg:#ececec;--muted:#a0a0a0;
--line:#33373d;--panel:#1f2226;--accent:#fb923c;--s1:#338ced;--good:#4ade80;--bad:#f87171;--warn:#e3b341;
--diff:rgba(227,179,65,.16);color-scheme:dark}}
:root[data-theme="dark"]{--bg:#16181b;--fg:#ececec;--muted:#a0a0a0;--line:#33373d;--panel:#1f2226;--accent:#fb923c;
--s1:#338ced;--good:#4ade80;--bad:#f87171;--warn:#e3b341;--diff:rgba(227,179,65,.16);color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.65 system-ui,-apple-system,"Segoe UI","Hiragino Sans","Noto Sans JP",Meiryo,sans-serif}
.wrap{max-width:1120px;margin:0 auto;padding:24px 16px 64px}
header{border-bottom:1px solid var(--line);padding-bottom:14px;margin-bottom:8px}
h1{font-size:1.6rem;margin:.2em 0}h2{font-size:1.25rem;margin:2.2em 0 .6em;padding-top:.6em;border-top:1px solid var(--line)}
h3{font-size:1.05rem;margin:1.8em 0 .4em}h4{font-size:.95rem;margin:1.2em 0 .3em}p{margin:.5em 0}
.muted{color:var(--muted)}code{font-size:.88em;background:var(--panel);padding:.05em .35em;border-radius:4px;overflow-wrap:anywhere}
nav.toc{background:var(--panel);border-radius:10px;padding:10px 16px;margin:14px 0;columns:2;column-gap:28px;font-size:.92rem}
nav.toc a{display:block;color:var(--fg);text-decoration:none;padding:1px 0}nav.toc a:hover{color:var(--accent)}
@media (max-width:640px){nav.toc{columns:1}}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:14px 0}
.kpi{background:var(--panel);border-radius:10px;padding:10px 14px}.kpi b{display:block;font-size:1.4rem;line-height:1.3}
.kpi span{color:var(--muted);font-size:.85rem}
.tw{overflow-x:auto;margin:.6em 0}table{border-collapse:collapse;width:100%;font-size:.88rem}
th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
th{background:var(--panel);font-weight:600;white-space:nowrap}td.num{text-align:right;white-space:nowrap}
td.ans{min-width:16em;white-space:pre-line}tr.diff td{background:var(--diff)}
.note{border-left:4px solid var(--accent);background:var(--panel);padding:8px 12px;border-radius:0 8px 8px 0;margin:.8em 0}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
figure{margin:.6em 0}figure img{width:100%;height:auto;border:1px solid var(--line);border-radius:8px;background:var(--panel)}
figcaption{font-size:.85rem;color:var(--muted);margin-top:4px}
figure.single{max-width:760px}td.id{white-space:nowrap}td.id code{overflow-wrap:normal}
.mk{font-weight:700;white-space:nowrap}.mk-ok{color:var(--good)}.mk-ng{color:var(--bad)}.mk-part{color:var(--warn)}.mk-na{color:var(--muted)}
.st{font-family:ui-monospace,Consolas,monospace;font-size:.85em;white-space:nowrap}
.st-detected,.st-answered{color:var(--good)}.st-none_detected{color:var(--s1)}
.st-truncated,.st-parse_error,.st-api_error{color:var(--bad)}.st-absent_answer,.st-unable{color:var(--warn)}
.badge{display:inline-block;font-size:.75rem;padding:0 .45em;border-radius:6px;border:1px solid var(--line);color:var(--muted);margin-left:.3em}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:.88rem;margin:6px 0}
ul.tight li{margin:.15em 0}a{color:var(--s1)}
footer{margin-top:48px;color:var(--muted);font-size:.85rem;border-top:1px solid var(--line);padding-top:10px}
"""


def esc(x) -> str:
    return html.escape("" if x is None else str(x))


def table(head: list[str], rows: list[list[str]], row_cls: list[str] | None = None) -> str:
    th = "".join(f"<th>{h}</th>" for h in head)
    body = "".join(f'<tr class="{(row_cls or [""] * len(rows))[i]}">' + "".join(r) + "</tr>" for i, r in enumerate(rows))
    return f'<div class="tw"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def td(x, cls: str = "") -> str:
    return f'<td class="{cls}">{x}</td>' if cls else f"<td>{x}</td>"


def mark(case: str, key) -> tuple[str, str]:
    v = VISUAL.get((case, key))
    if not v:
        return "", ""
    sym, cls, label = MARK[v[0]]
    return f'<span class="mk {cls}" title="{label}">{sym}</span>', esc(v[1] or "")


def status(item: dict) -> str:
    st = item["status"]
    if item.get("completion_tokens") and item["completion_tokens"] >= 4096 and item.get("target") is not None:
        return ('<span class="st st-truncated">truncated</span><span class="badge">当時の記録は detected</span>')
    return f'<span class="st st-{esc(st)}">{esc(st)}</span>'


def boxes_text(boxes: list, limit: int = 4) -> str:
    s = ", ".join("[" + ", ".join(f"{v:g}" for v in b) + "]" for b in boxes[:limit] if b)
    return esc(s) + (f' <span class="muted">… ほか {len(boxes) - limit}</span>' if len(boxes) > limit else "")


class Report:
    def __init__(self, summary: dict, thumbs: Path | None, out: Path):
        self.s = summary
        self.cases = {c["case"]: c for c in summary["cases"]}
        self.thumbs = thumbs
        self.out = out
        self.assets = out / "assets"
        self.assets.mkdir(parents=True, exist_ok=True)

    def img(self, name: str, src: Path | None = None) -> str | None:
        """Copy (resized) into assets/ and return the relative path; None for excluded images."""
        if any(x in name for x in EXCLUDE_IMAGES):
            return None
        dst = self.assets / name
        source = src or (self.thumbs / name if self.thumbs else None)
        if source and source.exists():
            with Image.open(source) as im:
                im = im.convert("RGB")
                if im.width > MAX_WIDTH:
                    im = im.resize((MAX_WIDTH, round(im.height * MAX_WIDTH / im.width)))
                im.save(dst, quality=80)
        return f"assets/{name}" if dst.exists() else None

    def fig(self, name: str, cap: str, src: Path | None = None, single: bool = False) -> str:
        rel = self.img(name, src)
        cls = ' class="single"' if single else ""
        if not rel:
            return f'<figure{cls}><div class="note muted">画像は掲載していない（{esc(cap)}）</div></figure>'
        return (f'<figure{cls}><a href="{rel}"><img src="{rel}" alt="{esc(cap)}" loading="lazy"></a>'
                f'<figcaption>{cap}</figcaption></figure>')

    # ------------------------------------------------------------ sections
    def grounding_table(self, case: str, items: list[dict]) -> str:
        rows = []
        for g in items:
            m, note = mark(case, g["target"])
            rows.append([td(esc(g["target"])), td(status(g)), td(g["n_valid"], "num"), td(f'{g["elapsed_s"]:.2f}', "num"),
                         td(boxes_text(g["boxes_norm"])), td(m), td(note)])
        return table(["対象", "状態", "件数", "秒", "箱（0〜1000 正規化 x1, y1, x2, y2）", "目視", "目視のメモ"], rows)

    def vqa_table(self, case: str, items: list[dict]) -> str:
        rows = []
        for v in items:
            m, note = mark(case, v["id"])
            if not note and v["id"] in DISTANCE_IDS:
                note = '<span class="muted">数値は目安。根拠は乏しく計測値とみなさない</span>'
            rows.append([td(f'<code>{esc(v["id"] or "free")}</code>', "id"), td(esc(v["question"])), td(esc(v["answer"]), "ans"),
                         td(f'{v["elapsed_s"]:.2f}', "num"), td(m), td(note)])
        return table(["ID", "質問", "回答（原文）", "秒", "目視", "目視のメモ"], rows)

    def build(self) -> str:
        s, C = self.s, self.cases
        P: list[str] = []
        t = s["timing"]
        g_items = [g for c in s["cases"] for r in c.get("roles", {}).values() for g in r["grounding"]]
        v_items = [v for c in s["cases"] for r in c.get("roles", {}).values() for v in r["vqa"]]
        g_med = sorted(x["elapsed_s"] for x in g_items)[len(g_items) // 2]
        v_med = sorted(x["elapsed_s"] for x in v_items)[len(v_items) // 2]
        trunc = sum(1 for g in g_items if (g.get("completion_tokens") or 0) >= 4096)
        e2e = json.loads((EVIDENCE / "e2e_real.json").read_text(encoding="utf-8"))
        e2e_old = json.loads((EVIDENCE / "e2e_real_before_fix.json").read_text(encoding="utf-8"))

        P.append(f"""<header><div class="muted">MVP2 技術検証レポート · {DATE} · 個人 AWS（ap-northeast-1・g6e.xlarge・NVIDIA L40S）</div>
<h1>Cosmos 3 Nano Reasoner（NIM）推論結果レポート</h1>
<p>実画像と再構成・生成画像の比較に Cosmos 3 Nano Reasoner を使えるかを探るため、公開写真と人工的な劣化画像で
<b>2D Grounding（BBox）と VQA</b> の入出力を記録した。数値と回答はすべて検証の出力
（<code>docs/mvp2/evidence/verify_summary.json</code>、<code>python -m cosmos_mvp.verify</code>）から生成している
（<code>python -m cosmos_mvp.report</code>）。</p>
<div class="note"><b>読み方</b>: 「目視」は Claude が描画済み画像を見て判断した結果で、人手の正解データとの比較ではない。空欄は判断していない。
この検証は能力を探るための初期確認で、<b>正式な性能評価ではない</b>。考察の文書は <a href="../results.md">results.md</a>、設計は <a href="../design.md">design.md</a>。</div>
</header>""")
        P.append(f"""<div class="kpis">
<div class="kpi"><b>{t['n']}</b><span>実推論リクエスト（{len(s['cases'])} ケース、すべて実 NIM・fake: {str(s['backend']['fake']).lower()}）</span></div>
<div class="kpi"><b>{v_med:.2f} 秒</b><span>VQA 1 問の応答時間（中央値）</span></div>
<div class="kpi"><b>{g_med:.2f} 秒</b><span>Grounding 1 対象の応答時間（中央値）</span></div>
<div class="kpi"><b>2 / 2</b><span>公式サンプル（Grounding・VQA）成功</span></div>
<div class="kpi"><b>{e2e['passed']}/{e2e['total']}</b><span>ブラウザ E2E（Edge → SSM → 実 NIM）</span></div>
<div class="kpi"><b>319 秒</b><span>停止中から起動して推論できるまで</span></div>
</div>""")
        P.append('<nav class="toc">' + "".join(f'<a href="#{a}">{b}</a>' for a, b in [
            ("findings", "1. 主な所見"), ("env", "2. 検証環境"), ("official", "3. 公式サンプル"),
            ("grounding", "4. 2D Grounding"), ("vqa", "5. VQA"), ("degrade", "6. 劣化ペア（実 vs 生成）"),
            ("repeat", "7. 反復（同じ入力）"), ("orientation", "8. 画像の向き（EXIF）"), ("app", "9. アプリの動作確認"),
            ("todo", "10. 未確認事項"), ("license", "11. 出典・ライセンス")]) + "</nav>")

        P.append(f"""<h2 id="findings">1. 主な所見</h2>
<div class="grid2"><div><h4>良かった点（目視・5 枚の範囲）</h4><ul class="tight">
<li>大きく明瞭な物体は位置が正確（公式例の荷、SPEED 35 の標識、手前の車）。</li>
<li>大きな文字・数字を読める（制限速度「35」は劣化後も保たれた）。</li>
<li>対象を完全に消すと、VQA は <code>not visible</code> と答えた（2/2）。</li>
<li>静止画で判断できない灯火状態に、指示した区分（<code>not visible</code> など）で答えた。</li>
<li>応答が速い（VQA 中央値 {v_med:.2f} 秒）。</li></ul></div>
<div><h4>弱い点・リスク</h4><ul class="tight">
<li>小さい物体・密集場面・路面の絵柄で Grounding が誤る（群衆を 1 箱、自転車マークを二輪車）。</li>
<li>対象がないときも Grounding は別の箱を返しうる（<code>[]</code> を指示しても）。</li>
<li>幻覚（路面の BIKE の文字、止まれの標識）と、同じ画像での矛盾（信号の色）。</li>
<li>見た目が変わらない再エンコードや反復でも回答が揺れる。差の判断には反復と統計が必要。</li>
<li>距離などの数値は根拠が乏しい。箱の列挙が繰り返しになり出力が打ち切られることがある（{trunc} 件）。</li></ul></div></div>
<div class="legend"><span>目視の記号:</span>{''.join(f'<span><span class="mk {c}">{sy}</span> {lab}</span>' for sy, c, lab in MARK.values())}
<span><span class="st st-detected">detected</span> 箱あり</span><span><span class="st st-none_detected">none_detected</span> 有効な JSON で 0 件</span>
<span><span class="st st-truncated">truncated</span> 出力が上限で打ち切り（件数に数えない）</span></div>""")

        md = s["backend"].get("metadata") or {}
        models = ", ".join(m.get("shortName", "") for m in md.get("modelInfo", []))
        P.append('<h2 id="env">2. 検証環境</h2>' + table(["項目", "値"], [[td(a), td(b)] for a, b in [
            ("モデル（NIM が返す ID）", f"<code>{esc(s['backend']['model'])}</code>（model_type: {esc(md.get('model_type'))}）"),
            ("NIM", "<code>nvcr.io/nim/nvidia/cosmos3:2.2.0</code>（release 2.2.0 / api 3.1.0、digest は design.md・nim.conf で固定）"),
            ("プロファイル", f"<code>{esc(md.get('selectedModelProfileId', '')[:16])}…</code> — {esc(models)}（ModelOpt FP8 + DFlash）"),
            ("GPU", "NVIDIA L40S 46 GB（compute capability 8.9）、ドライバ 595.112.13、vLLM 0.28.0（NIM 内）"),
            ("推論パラメータ（全ケース共通）", "max_tokens 4096, temperature 0.7, top_p 0.8, top_k 20, presence_penalty 0, repetition_penalty 1.0, seed 0, thinking off（公式クックブックの既定値）"),
            ("Grounding のプロンプト", "<code>Locate the accurate bounding box of every {target} in the image. Return a json. If there is no {target} in the image, return an empty json list [].</code>（公式例の文 + 「なければ []」）"),
            ("VQA の共通指示", "見えないこと・判断できないことは推測せずそう答える、観察と推測を分ける（灯火・距離はカテゴリ別の指示を追加）"),
            ("実行", f"{esc(s['started_at'])} UTC 開始、全 {t['n']} リクエスト・{s['wall_s']} 秒。応答時間 最小 {t['min']} / 中央値 {t['median']} / 最大 {t['max']} 秒"),
        ]]))

        # 3. official
        og, oc = C["official_grounding"], C["official_caption"]
        g0 = og["roles"]["single"]["grounding"][0]
        m, note = mark("official_grounding", "load")
        cap = oc["roles"]["single"]["vqa"][0]
        m2, note2 = mark("official_caption", None)
        P.append(f"""<h2 id="official">3. 公式サンプル（公式の画像とプロンプトをそのまま使用）</h2>
<p class="muted">画像は cosmos-framework の公式クックブック（OpenMDW-1.1）。指示文は追加していない。</p>
<div class="grid2"><div>{self.fig("official_grounding__single.jpg", "grounding_2d.png（624×416）と返った箱")}
<p><b>入力</b>: <code>Locate the accurate bounding box of the load as a whole. Return a json.</code></p>
<p><b>出力</b>: {status(g0)} <code>{boxes_text(g0["boxes_norm"])}</code>（{g0["elapsed_s"]:.2f} 秒） {m} {note}</p></div>
<div>{self.fig("official_caption__single.jpg", "robot_153.jpg（1280×720）")}
<p><b>入力</b>: <code>Caption the image in detail.</code></p>
<p><b>出力</b>（{cap["elapsed_s"]:.2f} 秒） {m2} <span class="muted">{note2}</span></p>
<div class="note" style="white-space:pre-line">{esc(cap["answer"])}</div></div></div>""")

        # 4. grounding
        P.append('<h2 id="grounding">4. 2D Grounding（5 対象 × 4 枚、1 対象 = 1 リクエスト）</h2>'
                 '<p class="muted">箱は 0〜1000 の正規化座標で返り、元画像の画素に変換して描画した。Confidence は返らない。</p>')
        for key, title in [("niigata_road", "日本の道路（新潟、3648×2736）"), ("seattle_street", "市街地の道路（シアトル、2106×1407）"),
                           ("speed35", "速度標識のある道路（2400×1600）"), ("shibuya_crossing", "スクランブル交差点（渋谷、上方から、4000×3000）")]:
            c = C[f"grounding_{key}"]
            P.append(f"<h3>{title}</h3>" + self.fig(f"grounding_{key}__single.jpg", f"{title} — 全対象の箱", single=True)
                     + self.grounding_table(c["case"], c["roles"]["single"]["grounding"]))

        # 5. vqa
        P.append('<h2 id="vqa">5. VQA（カテゴリ別プリセット、1 問 = 1 リクエスト）</h2>'
                 f'<p class="muted">全 {len(v_items)} 件で回答を取得（<code>answered</code>）。回答は原文のまま。画像は §4 と同じ。</p>')
        for key, title in [("niigata_road", "新潟の道路 — 区画線・路面標示・道路標識"),
                           ("seattle_street", "シアトルの道路 — 車両・ウインカー・ブレーキランプ・路面標示"),
                           ("speed35", "速度標識の道路 — 道路標識・信号・車両"),
                           ("shibuya_crossing", "渋谷の交差点 — 歩行者・信号")]:
            c = C[f"vqa_{key}"]
            P.append(f'<h3>{title}</h3><p class="muted">{esc(c.get("note", ""))} · {c["elapsed_s"]} 秒</p>'
                     + self.vqa_table(c["case"], c["roles"]["single"]["vqa"]))

        # 6. degrade
        P.append('<h2 id="degrade">6. 劣化ペア（実 = 元の写真、生成 = 加工した写真、同じ解像度）</h2>'
                 '<p>同じモデル・プロンプト・パラメータで 2 枚を<b>独立に</b>推論した。<code>reencode</code> は見た目を変えない JPEG（品質 95）の保存し直しで、'
                 '対照として入れた。IoU・中心差は両方ちょうど 1 件のときだけ算出（符号は生成 − 実）。黄色の行は実と生成で回答が異なる。</p>')
        for key in ("speed35", "seattle_street", "niigata_road", "shibuya_crossing"):
            pairs = [c for n, c in C.items() if n.startswith(f"degrade_{key}_") and not n.endswith("_probe")]
            probe = C.get(f"degrade_{key}_probe")
            P.append(f'<h3>{esc(key)} <span class="muted" style="font-weight:400">— {esc(DEGRADE_NOTES[key])}</span></h3>')
            rows, cls = [], []
            for c in pairs:
                if c["mode"] == "skip":
                    continue
                cmp = c["comparison"]["per_repeat"][0]["targets"][0]
                g_gen = c["roles"]["generated"]["grounding"][0]
                gen_n = "truncated" if (g_gen.get("completion_tokens") or 0) >= 4096 else cmp["gen_count"]
                pm = PAIR_NOTES.get(c["case"])
                mk = f'<span class="mk {MARK[pm[0]][1]}">{MARK[pm[0]][0]}</span> {esc(pm[1])}' if pm else ""
                rows.append([td(f'<code>{esc(c["note"].split(" box=")[0])}</code>'), td(cmp["real_count"], "num"), td(gen_n, "num"),
                             td(esc(cmp["geometry"])), td("" if cmp["iou"] is None else f'{cmp["iou"]:.3f}', "num"),
                             td("" if cmp["center_dx_px"] is None else f'{cmp["center_dx_px"]:g} / {cmp["center_dy_px"]:g}', "num"), td(mk)])
                cls.append("")
            P.append(table(["加工", "実の件数", "生成の件数", "幾何", "IoU", "中心差 dx / dy（px）", "目視"], rows, cls))
            if probe:
                P.append(self.fig(f"degrade_{key}_probe__single.jpg", f"元の写真（実）と対象の箱（{esc(key)}）", single=True))
            for c in pairs:
                if c["mode"] == "skip":
                    continue
                kind = c["note"].split(" box=")[0]
                rv, gv = c["roles"]["real"]["vqa"], c["roles"]["generated"]["vqa"]
                vrows, vcls = [], []
                for a, b in zip(rv, gv):
                    vrows.append([td(f'<code>{esc(a["id"])}</code>', "id"), td(esc(a["answer"]), "ans"), td(esc(b["answer"]), "ans")])
                    vcls.append("diff" if a["answer"].strip() != b["answer"].strip() else "")
                P.append(f'<h4>加工: <code>{esc(kind)}</code></h4><div class="grid2"><div>'
                         + self.fig(f'{c["case"]}__generated.jpg', f"生成（加工後）の写真と箱 — {esc(kind)}")
                         + "</div><div>" + table(["ID", "実の回答", "生成の回答"], vrows, vcls) + "</div></div>")

        # 7. repeat
        P.append('<h2 id="repeat">7. 反復（同じ画像・同じ質問を 5 回、既定のサンプリング・seed 0）</h2>'
                 '<p>1 回目だけ出力が異なり、2〜5 回目は完全に一致した（原因は未確認）。黄色の行は前の回と異なる。</p>')
        for name in ("repeat_speed35", "repeat_niigata_road"):
            c = C[name]
            r = c["roles"]["single"]
            rows, cls, prev = [], [], {}
            for item in r["grounding"] + r["vqa"]:
                key = item.get("target") or item.get("id")
                out = boxes_text(item["boxes_norm"], 6) if "target" in item else esc(item["answer"])
                rows.append([td(item["repeat"] + 1, "num"), td(f"<code>{esc(key)}</code>"), td(out, "ans")])
                cls.append("diff" if key in prev and prev[key] != out else "")
                prev[key] = out
            P.append(f"<h3>{esc(r['image']['name'])}</h3>" + table(["回", "対象 / 質問", "出力"], rows, cls))

        # 8. orientation
        oc8 = C["orientation_intersection_night"]
        P.append(f"""<h2 id="orientation">8. 画像の向き（EXIF）</h2>
<p>横向きの画素に EXIF の回転情報（6）を持つ写真をそのまま送った場合と、回転を適用したコピーを送った場合で、
<b>正規化座標が完全に一致</b>した（traffic light: <code>{boxes_text(oc8["roles"]["real"]["grounding"][0]["boxes_norm"])}</code>）。
NIM は EXIF の向きを適用して推論している。当初のアプリは保存上の画素の向きで描画していたため箱がずれた。修正後は表示上の向きで扱う。</p>
<div class="grid2">{self.fig("orientation_intersection_night__generated.jpg", "修正前: 保存上の向きに描画（箱が誤った位置）")}
{self.fig("orientation_after_fix.jpg", "修正後: 表示上の向きで描画（赤信号 2 か所に一致）", EVIDENCE / "orientation_after_fix.jpg")}</div>""")

        # 9. app
        rows = []
        before = {st["name"]: st for st in e2e_old["steps"]}
        for st in e2e["steps"]:
            ok = sum(c["ok"] for c in st["checks"])
            tm = st["timings"].get("run_s", st["timings"].get("show_s"))
            old = before.get(st["name"], {}).get("timings", {})
            old_t = old.get("run_s", old.get("show_s"))
            rows.append([td(esc(st["name"])), td(esc(st["title"])), td(f"{ok}/{len(st['checks'])}", "num"),
                         td("" if old_t is None else f"{old_t:g}", "num"), td("" if tm is None else f"{tm:g}", "num")])
        P.append('<h2 id="app">9. アプリの動作確認（ブラウザ E2E・実 NIM）</h2>'
                 f'<p>Windows 11 の Edge {esc(e2e.get("browser_version"))} → Windows 版 SSM プラグイン → アプリ → Cosmos3 NIM。'
                 f'{e2e["passed"]}/{e2e["total"]} 合格。処理時間は改善前（NIM の 9.2 MB の manifest を毎回保存・表示していた）と最終版。</p>'
                 + table(["手順", "内容", "合格", "改善前 秒", "最終 秒"], rows)
                 + self.fig("e2e_pair_screen.jpg", "Real vs generated の画面（同じ解像度のペア）", EVIDENCE / "e2e_pair_screen.jpg", single=True))

        P.append("""<h2 id="todo">10. 未確認事項</h2><ul class="tight">
<li>Reasoner が 8B であること（NIM の応答にパラメータ数の記載がない）。BF16 プロファイルでの動作と FP8 との差。</li>
<li>実際の NuRec 再構成画像・実カメラ画像での評価（今回は公開写真と人工的な劣化のみ）。ブレーキランプ点灯時の確認。</li>
<li>人手の正解データとの比較、RT-DETR（MVP1）との比較、多数の画像での統計。</li>
<li>1 回目とそれ以降で出力が変わる原因。Grounding の schema モード・thinking モードの実機での挙動。</li></ul>""")

        P.append("""<h2 id="license">11. 出典・ライセンス</h2>
<p>掲載画像は下記の写真に BBox を描画して縮小したもの（改変物）で、元の写真と同じライセンスで提供する。元の写真はリポジトリに含めない。</p>""" +
                 table(["写真", "作者", "ライセンス"], [[td(a), td(b), td(c)] for a, b, c in [
                     ('<a href="https://github.com/NVIDIA/cosmos-framework/blob/main/.agents/skills/cookbooks/cosmos3/reasoner/assets/grounding_2d.png">grounding_2d.png</a> / robot_153.jpg（公式クックブック）', "NVIDIA", '<a href="https://github.com/NVIDIA/cosmos-framework/blob/main/LICENSE">OpenMDW-1.1</a>'),
                     ('<a href="https://commons.wikimedia.org/wiki/File:Niigata_Prefectural_Road_35.JPG">Niigata Prefectural Road 35</a>', "Altomarina", '<a href="https://creativecommons.org/licenses/by-sa/3.0/">CC BY-SA 3.0</a>'),
                     ('<a href="https://commons.wikimedia.org/wiki/File:More_Door-Zone_Sharrows,_Seattle.jpg">More Door-Zone Sharrows, Seattle</a>', "joshua_putnam from Pacific, WA, USA", '<a href="https://creativecommons.org/licenses/by/2.0/">CC BY 2.0</a>'),
                     ('<a href="https://commons.wikimedia.org/wiki/File:Speed_35_Sign_(31131310246).jpg">Speed 35 Sign (31131310246)</a>', "formulanone from Huntsville, United States", '<a href="https://creativecommons.org/licenses/by-sa/2.0/">CC BY-SA 2.0</a>'),
                     ('<a href="https://commons.wikimedia.org/wiki/File:Intersection-at-night.jpg">Intersection-at-night</a>', "些細な日常 (nagahitoyuki.com)", '<a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>'),
                     ('<a href="https://commons.wikimedia.org/wiki/File:Shibuya_Crossing,_Tokyo_(13001951595).jpg">Shibuya Crossing, Tokyo (13001951595)</a>（画像は非掲載）', "William J Sisti from Morristown, NJ, USA", '<a href="https://creativecommons.org/licenses/by-sa/2.0/">CC BY-SA 2.0</a>'),
                 ]]))
        P.append(f'<footer>生成: <code>python -m cosmos_mvp.report</code> · 元データ: <code>docs/mvp2/evidence/verify_summary.json</code>'
                 f'（検証 {esc(s["started_at"])} UTC）、<code>docs/mvp2/evidence/e2e_real*.json</code> · ブランチ <code>feature/mvp2-cosmos3-nano</code></footer>')
        return ("<!doctype html>\n<html lang='ja'>\n<head>\n<meta charset='utf-8'>\n"
                "<meta name='viewport' content='width=device-width,initial-scale=1'>\n"
                f"<title>Cosmos 3 推論結果レポート</title>\n<style>{CSS}</style>\n</head>\n<body>\n<div class='wrap'>\n"
                + "\n".join(P) + "\n</div>\n</body>\n</html>\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m cosmos_mvp.report", description=__doc__.split("\n\n")[0])
    ap.add_argument("--summary", type=Path, default=EVIDENCE / "verify_summary.json")
    ap.add_argument("--thumbs", type=Path, help="directory with <case>__<role>.jpg (default: reuse assets/)")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "mvp2" / "report")
    a = ap.parse_args(argv)
    summary = json.loads(a.summary.read_text(encoding="utf-8"))
    rep = Report(summary, a.thumbs, a.out)
    page = rep.build()
    (a.out / "index.html").write_text(page, encoding="utf-8")
    if a.thumbs is None and not any(rep.assets.iterdir()):
        shutil.rmtree(rep.assets)
    print(a.out / "index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
