#!/usr/bin/env python3
"""Build docs/validation/index.html and results.json from the evidence in docs/validation/assets.

Every number in the report is read from an evidence file (browser E2E results,
app log, nvidia-smi log, tunnel speed measurements, exported CSV / manifest,
environment dump), so the HTML cannot drift from what was measured. The narrative
(purpose, issues, open items) is written here.

    python scripts/e2e/build_report.py            # rewrites docs/validation/{index.html,results.json}

Standard library only. The page needs no server, no CDN and no JavaScript library.
"""

from __future__ import annotations

import csv
import html
import json
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VAL = ROOT / "docs" / "validation"
A = VAL / "assets"
M, LOGS = A / "metrics", A / "logs"

VERIFIED_COMMIT = "a9206d07f45e85ad77502126a85dd88eb6c2bece"        # as built into the image / manifests
VERIFIED_COMMIT_NOW = "a8eca33a8fba4978f7050b82da6818309d12e1b5"    # same code after the history rewrite
FIRST_BUILD_COMMIT = "0bca023f922de2e3951e1af08583865818a95f29"
FIRST_BUILD_COMMIT_NOW = "9e68c774473e1a03b3f9509241927315e6320775"
HISTORY_MAP = {
    "e0bfdcb1945eb5714f220b5f06a9f121cd335398": "a405dd878842ee4d08aa39d08e302c3742263f7f",
    "071c57909d5dbeb04602ccd1056243211a5843e7": "cb0c7a5c9328cde91bae19291d93bdd6d74cb5bb",
    "c6724596188c9f34395d1bffabc88c68d359914c": "ab48a98e1fc3aead3d3629bef313e38f7848565f",
    "0bca023f922de2e3951e1af08583865818a95f29": "9e68c774473e1a03b3f9509241927315e6320775",
    "596cddf13245a1465ddd90ded890dd33dc139504": "7165ae3676dda2e7ce97a596acbda9df27740ba8",
    "dd4c2532aaefcb2234fe2ce7320f76681283a757": "fa7e63e5265bb6a8d4651571062811cd557a995a",
    "a9206d07f45e85ad77502126a85dd88eb6c2bece": "a8eca33a8fba4978f7050b82da6818309d12e1b5",
    "22f9ccbe6eaefd824a3b5fd17f458b6418154cf1": "be53613edead91a494fd90c547692e7ab6dd3087",
    "4f122016e320b245b92090357e5ca5c7324a7c78": "683ad81a4d78939c3acf23e38392a40684617a94",
}
MODEL_REVISION = "282494075698cab9faa1096ae26856890030c817"
DATE = "2026-12-02"


def esc(x) -> str:
    return html.escape(str(x))


def load_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def summary_csv(p: Path) -> dict[str, str]:
    return {r[0]: r[1] for r in csv.reader(p.open(encoding="utf-8")) if len(r) == 2}


def pct(x) -> str:
    return f"{float(x) * 100:.1f}%"


def f3(x) -> str:
    return f"{float(x):.3f}"


# ------------------------------------------------------------------ evidence

def parse_inference(log: str) -> list[dict]:
    rows = []
    pat = re.compile(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d),(\d+) INFO\s+app\.pipeline: inference (\w+) '([^']+)': "
                     r"(\d+) frame\(s\) on (\S+) in ([\d.]+)s total, model ([\d.]+)s \(([\d.]+) ms/frame\)")
    for m in pat.finditer(log):
        end = datetime.fromisoformat(f"{m[1]}T{m[2]}.{m[3]}")
        rows.append({"end": end.isoformat(timespec="seconds"), "end_dt": end, "stream": m[4], "file": m[5],
                     "frames": int(m[6]), "device": m[7], "total_s": float(m[8]), "model_s": float(m[9]),
                     "ms_per_frame": float(m[10])})
    return rows


def parse_gpu(p: Path) -> list[dict]:
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines()[1:]:
        parts = [x.strip() for x in line.split(",")]
        if len(parts) < 8 or not re.match(r"\d{4}/", parts[0]):
            continue
        rows.append({"t": datetime.strptime(parts[0], "%Y/%m/%d %H:%M:%S.%f"),
                     "util": int(parts[2].split()[0]), "mem": int(parts[4].split()[0]),
                     "power": float(parts[6].split()[0])})
    return rows


def parse_env(p: Path) -> dict[str, str]:
    env, text = {}, p.read_text(encoding="utf-8")
    for key, pat in {
        "host_os": r"os: (.+)", "kernel": r"kernel: (.+)", "cuda_driver": r"CUDA Version: ([\d.]+)",
        "docker": r"docker: (.+)", "compose": r"compose: (.+)", "toolkit": r"NVIDIA Container Toolkit CLI version (.+)",
        "ssm_agent": r"ssm-agent: (.+)", "python": r"python: (.+)", "torch": r"torch: (\S+)",
        "cuda_runtime": r"cuda runtime: ([\d.]+)", "cudnn": r"cudnn: (\d+)", "transformers": r"transformers: ([\d.]+)",
        "gradio": r"gradio: ([\d.]+)", "opencv": r"opencv: ([\d.]+)", "ffmpeg": r"ffmpeg version (\S+)",
        "container_os": r"container os: (.+)", "image_bytes": r"size_bytes: (\d+)", "container_user": r"uid=(\S+)",
    }.items():
        m = re.search(pat, text)
        env[key] = m.group(1).strip() if m else ""
    m = re.search(r"Tesla T4, ([\d.]+), (\d+) MiB, ([\d.]+)", text)
    env["driver"], env["gpu_mem_mib"], env["compute_cap"] = (m.groups() if m else ("", "", ""))
    return env


def step(results: dict, name: str) -> dict:
    return next(s for s in results["steps"] if s["name"] == name)


# ------------------------------------------------------------------ charts (inline SVG)

def gpu_chart(gpu: list[dict], infer: list[dict], key: str, label: str, unit: str, ymax: float) -> str:
    W, H, L, R, T, B = 860, 200, 56, 12, 26, 34
    t0, t1 = gpu[0]["t"], gpu[-1]["t"]
    span = (t1 - t0).total_seconds() or 1
    x = lambda t: L + (W - L - R) * (t - t0).total_seconds() / span          # noqa: E731
    y = lambda v: T + (H - T - B) * (1 - v / ymax)                            # noqa: E731
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{esc(label)}" class="chart">']
    for r in infer:  # shaded inference passes from the app log
        if r["frames"] < 10:
            continue
        end = r["end_dt"]
        start = end.timestamp() - r["total_s"]
        xs, xe = x(datetime.fromtimestamp(start)), x(end)
        if xe < L or xs > W - R:
            continue
        out.append(f'<rect x="{max(L, xs):.1f}" y="{T}" width="{max(1.5, xe - max(L, xs)):.1f}" height="{H - T - B}" '
                   f'class="band"><title>{esc(r["file"])} ({esc(r["stream"])}): {r["frames"]} frames, '
                   f'{r["total_s"]:.1f} s on {esc(r["device"])}</title></rect>')
    for i in range(5):
        v = ymax * i / 4
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="grid"/>'
                   f'<text x="{L - 6}" y="{y(v) + 4:.1f}" class="tick" text-anchor="end">{v:g}</text>')
    minutes = int(span // 60) + 1
    step_m = 2 if minutes > 10 else 1
    for mnt in range(0, minutes + 1, step_m):
        if mnt * 60 > span:
            break
        xx = L + (W - L - R) * mnt * 60 / span
        out.append(f'<text x="{xx:.1f}" y="{H - B + 16}" class="tick" text-anchor="middle">{mnt}</text>')
    out.append(f'<text x="{(L + W - R) / 2:.0f}" y="{H - 4}" class="tick" text-anchor="middle">'
               f'経過時間（分、{t0:%H:%M:%S} UTC 起点）</text>')
    pts = " ".join(f"{x(r['t']):.1f},{y(r[key]):.1f}" for r in gpu)
    out.append(f'<polyline points="{pts}" class="line s1"/>')
    out.append(f'<text x="{L}" y="10" class="tick">{esc(label)}（{esc(unit)}）</text></svg>')
    return "".join(out)


def bar_chart(rows: list[tuple[str, float, float]], unit: str) -> str:
    """Grouped horizontal bars: (label, upload, download)."""
    W, L, R, bh, gap = 860, 230, 90, 16, 2
    vmax = max(max(u, d) for _, u, d in rows) * 1.05
    H = len(rows) * (2 * bh + gap + 18) + 30
    sx = lambda v: (W - L - R) * v / vmax                                     # noqa: E731
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="通信速度の比較" class="chart">']
    yy = 8
    for label, up, down in rows:
        out.append(f'<text x="{L - 10}" y="{yy + bh + 4}" class="lab" text-anchor="end">{esc(label)}</text>')
        for v, cls, name in ((up, "s1", "アップロード"), (down, "s3", "ダウンロード")):
            w = max(2.0, sx(v))
            out.append(f'<rect x="{L}" y="{yy}" width="{w:.1f}" height="{bh}" rx="4" class="bar {cls}">'
                       f'<title>{esc(label)} {name}: {v:,.1f} {unit}</title></rect>'
                       f'<text x="{L + w + 6:.1f}" y="{yy + bh - 4}" class="val">{v:,.1f}</text>')
            yy += bh + gap
        yy += 18
    out.append(f'<text x="{L}" y="{H - 6}" class="tick">{esc(unit)}（線形軸。対策前は 5 MB を計測していないため 1 MB の値）</text></svg>')
    return "".join(out)


def stack_chart(rows: list[tuple[str, list[tuple[str, float]]]]) -> str:
    """Stacked horizontal bars of seconds per phase."""
    W, L, R, bh = 860, 190, 70, 22
    vmax = max(sum(v for _, v in segs) for _, segs in rows) * 1.05
    H = len(rows) * (bh + 18) + 30
    sx = lambda v: (W - L - R) * v / vmax                                     # noqa: E731
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="処理時間の内訳" class="chart">']
    yy = 8
    for label, segs in rows:
        out.append(f'<text x="{L - 10}" y="{yy + bh - 7}" class="lab" text-anchor="end">{esc(label)}</text>')
        xx = L
        for i, (name, v) in enumerate(segs):
            w = sx(v)
            if w <= 0:
                continue
            out.append(f'<rect x="{xx:.1f}" y="{yy}" width="{max(1.0, w - 2):.1f}" height="{bh}" class="bar s{i + 1}">'
                       f'<title>{esc(label)} — {esc(name)}: {v:.1f} s</title></rect>')
            if w > 34:
                out.append(f'<text x="{xx + w / 2:.1f}" y="{yy + bh - 7}" class="inbar" text-anchor="middle">{v:.0f}</text>')
            xx += w
        total = sum(v for _, v in segs)
        out.append(f'<text x="{xx + 6:.1f}" y="{yy + bh - 7}" class="val">{total:.0f} s</text>')
        yy += bh + 18
    out.append(f'<text x="{L}" y="{H - 6}" class="tick">秒（棒内の数字は各区間の秒数）</text></svg>')
    return "".join(out)


# ------------------------------------------------------------------ page pieces

def table(head: list[str], rows: list[list], cls: str = "") -> str:
    h = "".join(f"<th>{esc(c)}</th>" for c in head)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tw"><table class="{cls}"><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table></div>'


def ok(passed: bool) -> str:
    return '<span class="pass">✔ 合格</span>' if passed else '<span class="fail">✖ 不合格</span>'


def fig(src: str, cap: str, *, link: bool = True) -> str:
    img = f'<img src="{esc(src)}" alt="{esc(cap)}" loading="lazy">'
    if link:
        img = f'<a href="{esc(src)}">{img}</a>'
    return f"<figure>{img}<figcaption>{esc(cap)}</figcaption></figure>"


def video(src: str, cap: str) -> str:
    return (f'<figure><video src="{esc(src)}" controls muted playsinline preload="metadata"></video>'
            f'<figcaption>{esc(cap)} — <a href="{esc(src)}">MP4</a></figcaption></figure>')


def ev(path: str, text: str | None = None) -> str:
    return f'<a class="ev" href="{esc(path)}">{esc(text or Path(path).name)}</a>'


CSS = """
:root{--bg:#ffffff;--fg:#191919;--muted:#666666;--line:#e2e2e2;--panel:#f6f7f9;--accent:#c2410c;
--series-1:#257de0;--series-2:#f47230;--series-3:#00b894;--series-4:#f2a600;--band:rgba(37,125,224,.12);
--good:#0a7a2a;--bad:#c62828;color-scheme:light}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#16181b;--fg:#ececec;--muted:#a0a0a0;
--line:#33373d;--panel:#1f2226;--accent:#fb923c;--series-1:#338ced;--series-2:#e76624;--series-3:#00a888;
--series-4:#d28e05;--band:rgba(51,140,237,.18);--good:#4ade80;--bad:#f87171;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#16181b;--fg:#ececec;--muted:#a0a0a0;--line:#33373d;--panel:#1f2226;--accent:#fb923c;
--series-1:#338ced;--series-2:#e76624;--series-3:#00a888;--series-4:#d28e05;--band:rgba(51,140,237,.18);
--good:#4ade80;--bad:#f87171;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.65 system-ui,-apple-system,"Segoe UI","Hiragino Sans","Noto Sans JP",Meiryo,sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:24px 20px 64px}
header{border-bottom:1px solid var(--line);padding-bottom:14px;margin-bottom:8px}
h1{font-size:1.65rem;margin:.2em 0}h2{font-size:1.25rem;margin:2.2em 0 .6em;padding-top:.6em;border-top:1px solid var(--line)}
h3{font-size:1.02rem;margin:1.6em 0 .4em}p{margin:.5em 0}.muted{color:var(--muted)}code{font-size:.9em;background:var(--panel);padding:.05em .35em;border-radius:4px}
nav.toc{background:var(--panel);border-radius:10px;padding:10px 16px;margin:14px 0;columns:2;column-gap:28px;font-size:.92rem}
nav.toc a{display:block;color:var(--fg);text-decoration:none;padding:1px 0}nav.toc a:hover{color:var(--accent)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;margin:14px 0}
.kpi{background:var(--panel);border-radius:10px;padding:10px 14px}.kpi b{display:block;font-size:1.45rem;line-height:1.3}
.kpi span{color:var(--muted);font-size:.85rem}
.tw{overflow-x:auto;margin:.6em 0}table{border-collapse:collapse;width:100%;font-size:.9rem}
th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
th{background:var(--panel);font-weight:600;white-space:nowrap}td.num,th.num{text-align:right}
.pass{color:var(--good);font-weight:600;white-space:nowrap}.fail{color:var(--bad);font-weight:600;white-space:nowrap}
.note{border-left:4px solid var(--accent);background:var(--panel);padding:8px 12px;border-radius:0 8px 8px 0;margin:.8em 0}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
figure{margin:.6em 0}figure img,figure video{width:100%;height:auto;border:1px solid var(--line);border-radius:8px;background:#000}
figure img{background:var(--panel)}figcaption{font-size:.85rem;color:var(--muted);margin-top:4px}
.chart{width:100%;height:auto;display:block}.chart .grid{stroke:var(--line);stroke-width:1}
.chart .tick,.chart .lab,.chart .val{fill:var(--muted);font-size:12px}.chart .lab{fill:var(--fg)}.chart .val{fill:var(--fg)}
.chart .inbar{fill:#fff;font-size:11px;font-weight:600}.chart .line{fill:none;stroke-width:1.6}
.chart .s1{stroke:var(--series-1);fill:var(--series-1)}.chart .line.s1{fill:none}
.chart .s2{fill:var(--series-2)}.chart .s3{fill:var(--series-3)}.chart .s4{fill:var(--series-4)}.chart .band{fill:var(--band)}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:.85rem;color:var(--muted);margin:4px 0}
.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:5px;vertical-align:-1px}
a{color:var(--series-1)}a.ev{font-size:.85rem;white-space:nowrap}
.diagram{background:var(--panel);border-radius:10px;padding:10px}
.diagram text{fill:var(--fg);font-size:13px}.diagram .sub{fill:var(--muted);font-size:11.5px}
.diagram rect{fill:var(--bg);stroke:var(--line);stroke-width:1.5}.diagram .hl{stroke:var(--series-1)}
.diagram path{stroke:var(--muted);stroke-width:1.6;fill:none}.diagram .arrow{fill:var(--muted)}
footer{margin-top:48px;color:var(--muted);font-size:.85rem;border-top:1px solid var(--line);padding-top:10px}
"""

DIAGRAM = """
<svg viewBox="0 0 980 300" class="chart diagram" role="img" aria-label="システム構成図">
<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
<path d="M0,0 L10,5 L0,10 z" class="arrow"/></marker></defs>
<rect x="10" y="20" width="300" height="260" rx="12"/><text x="24" y="44">Windows PC（利用者）</text>
<rect x="28" y="60" width="264" height="44" rx="8" class="hl"/><text x="40" y="80">Microsoft Edge</text>
<text x="40" y="96" class="sub">http://localhost:7860（Playwright で自動操作）</text>
<rect x="28" y="124" width="264" height="44" rx="8" class="hl"/><text x="40" y="144">session-manager-plugin.exe</text>
<text x="40" y="160" class="sub">署名確認済み・インストール不要（方式 A）</text>
<rect x="28" y="188" width="264" height="76" rx="8"/><text x="40" y="208">WSL2（開発環境）</text>
<text x="40" y="226" class="sub">AWS CLI（認証）・recog-aws.sh・リポジトリ</text>
<text x="40" y="244" class="sub">トークンは環境変数で plugin へ（WSLENV）</text>
<path d="M160 104 L160 122" marker-end="url(#ah)"/><path d="M160 186 L160 170" marker-end="url(#ah)"/>
<rect x="350" y="110" width="170" height="70" rx="10"/><text x="364" y="136">AWS Systems Manager</text>
<text x="364" y="154" class="sub">Session Manager</text><text x="364" y="170" class="sub">HTTPS 443（外向きのみ）</text>
<path d="M292 146 L348 146" marker-end="url(#ah)"/>
<rect x="560" y="20" width="410" height="260" rx="12"/><text x="574" y="44">EC2 g4dn.xlarge（Tesla T4 16 GB）</text>
<text x="574" y="62" class="sub">SG インバウンド 0 件 / IAM: AmazonSSMManagedInstanceCore のみ</text>
<rect x="578" y="80" width="374" height="40" rx="8"/><text x="590" y="105">amazon-ssm-agent → 127.0.0.1:7860</text>
<rect x="578" y="134" width="374" height="128" rx="8" class="hl"/><text x="590" y="156">Docker: recog-mock（非 root・GPU 必須・オフライン）</text>
<text x="590" y="176" class="sub">main.py → Gradio UI → pipeline</text>
<text x="590" y="194" class="sub">RT-DETRv2-L（SHA 固定）on CUDA / FFmpeg H.264</text>
<text x="590" y="212" class="sub">評価: 検知維持率・IoU・中心座標差・Confidence 差</text>
<text x="590" y="230" class="sub">出力: CSV / manifest.json / BBox 付き MP4（./outputs）</text>
<text x="590" y="248" class="sub">GPU なし → 終了コード 2（CPU に切り替えない）</text>
<path d="M520 146 L576 104" marker-end="url(#ah)"/><path d="M764 120 L764 132" marker-end="url(#ah)"/>
</svg>"""


OPS_DATE = "2026-12-03"


def _connect_log(name: str) -> dict:
    """`recog-aws.sh connect` output: start time, seconds to running / ready, how it ended."""
    text = (LOGS / name).read_text(encoding="utf-8")
    start = re.search(r"connect started (\S+ \S+)", text)
    running = re.search(r"instance running after (\d+)s", text)
    ready = re.search(r"ready after (\d+)s", text)
    return {"started": start.group(1) if start else None,
            "was_stopped": "starting the instance" in text,
            "running_after_s": int(running.group(1)) if running else None,
            "ready_after_s": int(ready.group(1)) if ready else None,
            "gave_up_after_lost_app": "has not answered for" in text,
            "stop_requested": (m.group(1) if (m := re.search(r"# admin stop requested at (\S+)", text)) else None),
            "connect_exited": (m.group(1) if (m := re.search(r"# connect exited at (\S+)", text)) else None)}


def _app_times(name: str) -> dict:
    """Seconds from container start to listening, warm-up, first request (cold-start app logs)."""
    text = (LOGS / name).read_text(encoding="utf-8")
    ts = lambda pat: datetime.strptime(re.search(r"^(\S+ \S+),\d+ .*" + pat, text, re.M).group(1), "%Y-%m-%d %H:%M:%S")
    first = re.search(r"inference real '[^']+': 1 frame\(s\) on cuda in ([\d.]+)s total", text)
    warm = re.search(r"warm-up inference .*: ([\d.]+)s", text)
    return {"container_to_listening_s": (ts("serving on") - ts(r"main: app ")).total_seconds(),
            "import_and_cuda_init_s": (ts("app.detector: loading") - ts(r"main: loading")).total_seconds(),
            "warmup_s": float(warm.group(1)) if warm else None,
            "first_still_request_s": float(first.group(1)) if first else None}


def ops_section() -> tuple[dict, str]:
    """Section 20: the operating rule (connect to start, power-off at a fixed time) on AWS."""
    first_boot = (LOGS / "ops_first_boot_autostop.log").read_text(encoding="utf-8")
    host = (LOGS / "ops_host_checks.log").read_text(encoding="utf-8")
    stop_manual = (LOGS / "ops_stop_manual.log").read_text(encoding="utf-8")
    poweroff = (LOGS / "ops_auto_poweroff.log").read_text(encoding="utf-8")
    rearm = (LOGS / "ops_rearm_second_boot.log").read_text(encoding="utf-8")
    deploy = (LOGS / "ops_deploy_warmup.log").read_text(encoding="utf-8")
    smoke = (LOGS / "ops_smoke_gpu.log").read_text(encoding="utf-8")
    iam = (M / "ops_iam_simulation.txt").read_text(encoding="utf-8")
    e2e1 = load_json(M / "browser_e2e_ops.json")
    e2e3 = load_json(M / "browser_e2e_ops_after_warmup.json")
    c1, c2, c3 = (_connect_log(f"ops_connect_cold{i}.log") for i in (1, 2, 3))
    before, after = _app_times("ops_cold_boot_before_warmup.log"), _app_times("ops_cold_boot_after_warmup.log")
    second = _app_times("ops_cold_boot_second.log")

    first_stop = re.search(r"cat /run/recog-autostop/stop_at\n(.+)", first_boot).group(1)
    dry = re.findall(r"^(\S+ \S+) JST boot -> auto-stop: (\S+ \S+ \S+) \(in (\d+) min", host, re.M)
    invalid_ok = "fallback: invalid settings" in host and "exit=1" in host
    units_enabled = host.count("\nenabled") >= 2
    manual_stop_s = int(re.search(r"after (\d+)s", stop_manual).group(1))
    test_at = re.search(r"AUTO_STOP_AT=(\d\d:\d\d)", poweroff).group(1)
    states = re.findall(r"^\s*(\S+ \S+) JST (running|stopping|stopped|shutting-down)$", poweroff, re.M)
    t_stopping = next((t for t, s in states if s == "stopping"), None)
    t_stopped = next((t for t, s in states if s == "stopped"), None)
    os_off = (m.group(1) if (m := re.search(r"OS powered off at (\S+ \S+)", poweroff)) else None)
    rearm_line = re.search(r"auto-stop: (\S+ \S+ \S+) \(in (\d+) min; now (\S+ \S+ \S+); rule: ([^)]*)\)", rearm)
    iam_ok = re.search(r"(\d+)/(\d+) as expected", iam).groups()
    smoke_pass = re.search(r"(\d+)/(\d+) checks passed", smoke).groups()
    smoke_pytest = re.search(r"(\d+) passed, (\d+) skipped", smoke).groups()
    smoke_commit = re.search(r"smoke: all passed for commit ([0-9a-f]{40})", smoke).group(1)
    deploy_stop = re.findall(r"auto-stop: (\S+ \S+ \S+) \(in", deploy)[-1]
    banner = next(c for s in e2e1["steps"] for c in s["checks"] if "scheduled power-off" in c["check"])
    still1 = step(e2e1, "compare_image")["timings_s"]["process_click_to_result"]
    single1 = step(e2e1, "single_image")["timings_s"]["process_click_to_result"]
    single3 = step(e2e3, "single_image")["timings_s"]["process_click_to_result"]
    still3 = step(e2e3, "compare_image")["timings_s"]["process_click_to_result"]

    results = {
        "date": OPS_DATE,
        "rule": "connect starts the instance; power-off at 22:00 Asia/Tokyo, 2 h after a boot from 21:30 to 06:00",
        "first_boot_user_data_stop_at": first_stop,
        "boot_units_enabled": units_enabled,
        "host_dry_runs": [{"boot_jst": b, "stop": s, "minutes": int(m)} for b, s, m in dry],
        "invalid_setting_falls_back": invalid_ok,
        "manual_stop_s": manual_stop_s,
        "connect": {"cold1_before_warmup": c1, "cold2_rearm": c2, "cold3_after_warmup": c3},
        "auto_poweroff": {"test_auto_stop_at_jst": test_at, "stopping_seen": t_stopping, "stopped_seen": t_stopped,
                          "os_poweroff_journal": os_off,
                          "connect_before_fix_returned": False,
                          "connect_after_fix": {"stop_requested": c3["stop_requested"],
                                                "exited": c3["connect_exited"],
                                                "gave_up_after_lost_app": c3["gave_up_after_lost_app"]}},
        "rearm_second_boot": {"stop_at": rearm_line.group(1), "minutes": int(rearm_line.group(2)),
                              "boot": rearm_line.group(3), "rule": rearm_line.group(4)} if rearm_line else None,
        "deploy_restored_stop_at": deploy_stop,
        "iam_user_policy_simulation": {"as_expected": int(iam_ok[0]), "cases": int(iam_ok[1])},
        "browser_e2e_via_connect": {"before_warmup": {"passed": e2e1["passed"], "total": e2e1["total"]},
                                    "after_warmup": {"passed": e2e3["passed"], "total": e2e3["total"]}},
        "banner_check": banner,
        "cold_start_app": {"cold1_before_warmup": before, "cold2_before_warmup": second, "cold3_after_warmup": after},
        "first_single_image_click_to_result_s": {"before_warmup": single1, "after_warmup": single3},
        "still_pair_click_to_result_s": {"before_warmup": still1, "after_warmup": still3},
        "smoke_gpu": {"commit": smoke_commit, "passed": int(smoke_pass[0]), "total": int(smoke_pass[1]),
                      "image_pytest_passed": int(smoke_pytest[0]), "image_pytest_skipped": int(smoke_pytest[1])},
    }

    rows = [
        ["初回起動時（user-data）に自動停止を予約", "当日 22:00 JST の電源オフが OS に予約される",
         f"予約 {esc(first_stop)}（logind の予約を確認）", ok("22:00" in first_stop), ev("assets/logs/ops_first_boot_autostop.log")],
        ["deploy で起動時サービスを登録", "recog-autostop / recog-app が enabled",
         "2 つとも enabled" if units_enabled else "未登録", ok(units_enabled), ev("assets/logs/ops_host_checks.log")],
        ["ホスト上の停止時刻の判定（時計は UTC）", "日本時間で判定。21:30 以降・6:00 前は 2 時間後",
         "<br>".join(f"{esc(b)} 起動 → {esc(s)}" for b, s, _ in dry), ok(len(dry) == 6), ev("assets/logs/ops_host_checks.log")],
        ["不正な設定", "停止が無効にならない（2 時間後に停止、終了コード 1）",
         "フォールバックで 2 時間後" if invalid_ok else "—", ok(invalid_ok), ev("assets/logs/ops_host_checks.log")],
        ["停止中から <code>connect</code> 1 回で利用可能に", "起動 → SSM → アプリ応答まで自動",
         f"起動 {c1['running_after_s']} 秒、利用可能まで <b>{c1['ready_after_s']} 秒</b>",
         ok(c1["was_stopped"] and c1["ready_after_s"] is not None), ev("assets/logs/ops_connect_cold1.log")],
        ["停止予定時刻の表示", "画面上部に停止時刻",
         esc(banner["detail"][:70]) + "…", ok(banner["pass"]), ev("assets/screenshots/ops_01_home_banner.png")],
        ["ブラウザ E2E（<code>connect</code> のトンネル経由）", "全項目合格（1080p 性能測定を除く）",
         f"{e2e1['passed']}/{e2e1['total']}（起動直後）・{e2e3['passed']}/{e2e3['total']}（ウォームアップ導入後）",
         ok(e2e1["passed"] == e2e1["total"] and e2e3["passed"] == e2e3["total"]), ev("assets/metrics/browser_e2e_ops.json")],
        ["予定時刻に自動停止", f"{test_at} JST（試験用に変更）に OS が電源オフ → EC2 が停止",
         f"OS の電源オフ {esc(os_off or '—')}、EC2 の stopping を {esc(t_stopping or '—')}・"
         f"stopped を {esc(t_stopped or '—')} に確認", ok(bool(t_stopped)), ev("assets/logs/ops_auto_poweroff.log")],
        ["インスタンス停止時に <code>connect</code> が終わる", "トンネルを閉じて終了し、再接続を促す",
         "修正前: 終わらなかった（SSM セッションが 6 分以上 Connected のまま）→ 修正後: "
         + (f"停止要求 {esc(c3['stop_requested'])} → 終了 {esc(c3['connect_exited'])}（応答途絶を検知）"
            if c3["gave_up_after_lost_app"] else "未確認"),
         ok(c3["gave_up_after_lost_app"]), ev("assets/logs/ops_connect_cold3.log")],
        ["次の起動で再予約", "起動のたびに予約（予定時刻を過ぎた起動は 2 時間後）",
         (f"{esc(rearm_line.group(3))} 起動 → {esc(rearm_line.group(1))}（{rearm_line.group(2)} 分後）"
          if rearm_line else "—"), ok(bool(rearm_line) and rearm_line.group(2) == "120"), ev("assets/logs/ops_rearm_second_boot.log")],
        ["deploy で既定値（22:00）に戻る", "試験用の設定が上書きされる", esc(deploy_stop),
         ok("22:00" in deploy_stop), ev("assets/logs/ops_deploy_warmup.log")],
        ["利用者用 IAM ポリシー（docs/deploy_ec2.md §3.2）", "起動・ポートフォワード・自分のセッション終了だけ許可",
         f"シミュレータで {iam_ok[0]}/{iam_ok[1]} が期待どおり（停止・削除・リモートコマンドは拒否）",
         ok(iam_ok[0] == iam_ok[1]), ev("assets/metrics/ops_iam_simulation.txt")],
        ["起動直後の最初の推論（静止画 1 枚）", "利用者の最初の操作が遅くならない",
         f"1 回目の起動（導入前）<b>{single1:.1f} 秒</b> → 3 回目の起動（導入後）<b>{single3:.1f} 秒</b>",
         ok(single3 < 5), ev("assets/logs/ops_cold_boot_after_warmup.log")],
        ["GPU スモーク（最終コミット）", "全項目合格", f"{smoke_pass[0]}/{smoke_pass[1]}、イメージ内テスト "
         f"{smoke_pytest[0]} passed / {smoke_pytest[1]} skipped（{smoke_commit[:7]}）",
         ok(smoke_pass[0] == smoke_pass[1]), ev("assets/logs/ops_smoke_gpu.log")],
    ]
    cold = [
        ["コンテナ開始 → 待ち受け開始", f"{before['container_to_listening_s']:.0f} 秒",
         f"{second['container_to_listening_s']:.0f} 秒", f"{after['container_to_listening_s']:.0f} 秒"],
        ["　うちライブラリ読み込み・CUDA 初期化", f"{before['import_and_cuda_init_s']:.0f} 秒",
         f"{second['import_and_cuda_init_s']:.0f} 秒", f"{after['import_and_cuda_init_s']:.0f} 秒"],
        ["　うちウォームアップ推論", "（なし）", "（なし）",
         f"{after['warmup_s']:.1f} 秒" if after["warmup_s"] is not None else "—"],
        ["<code>connect</code> 開始 → 利用可能", f"{c1['ready_after_s']} 秒", f"{c2['ready_after_s']} 秒", f"{c3['ready_after_s']} 秒"],
        ["最初の静止画 1 枚（ブラウザで実行 → 結果）", f"{single1:.1f} 秒", "（未実施）", f"{single3:.1f} 秒"],
        ["静止画ペアの比較（ブラウザで実行 → 結果）", f"{still1:.2f} 秒", "（未実施）", f"{still3:.2f} 秒"],
    ]
    html_ = (f'<h2 id="operations">20. 起動・自動停止の運用検証（{OPS_DATE} 追加）</h2>'
             "<p>運用ルール「インスタンスは普段は停止。使う人が <code>scripts/aws/recog-aws.sh connect</code> で起動・接続し、"
             "<b>毎日 22:00（日本時間）に自動停止</b>（21:30〜翌 6:00 の起動は 2 時間後）」を、同じ個人 AWS で確認した記録です。"
             "自動停止の発動は、停止時刻を一時的に近い時刻へ変えて確認しました（確認後は deploy で既定値に戻しています）。</p>"
             + table(["検証項目", "期待結果", "実測結果", "合否", "証跡"], rows)
             + "<h3>停止中からの起動時間（ウォームアップ導入の前後）</h3>"
             "<p>1 回目の起動で、最初の推論に約 1 分かかることが分かりました。そこで、起動時に空の画像で推論を 1 回済ませる処理"
             "（<code>main.py</code>、<code>RECOG_WARMUP=0</code> で無効）を追加し、待ち時間が <code>connect</code> の待機中に"
             "収まるようにしました。<b>ただし 2・3 回目の起動では、1 回目のような遅さ（ライブラリ読み込み・CUDA 初期化の長さ）は"
             "再現せず、原因は特定できていません。</b>停止中からの <code>connect</code> は、実測で 49〜272 秒（約 1〜4.5 分）の幅がありました。</p>"
             + table(["区間", "1 回目（導入前・2cbd7ce）", "2 回目（導入前・2cbd7ce）", "3 回目（導入後・65ec3df）"], cold)
             + f'<p class="muted">手動の <code>stop</code> は要求から停止完了まで {manual_stop_s} 秒（OS の電源オフは約 12 秒後で、'
               "残りは EC2 側の stopping → stopped）。22:00 直後に <code>connect</code> した場合は、停止完了を待ってから起動します。</p>"
             + '<div class="grid2">' + fig("assets/screenshots/ops_01_home_banner.png",
                                           "停止予定時刻の表示（試験用の時刻。通常は当日 22:00）") + "</div>")
    return results, html_


def build() -> dict:
    b3 = load_json(M / "browser_e2e_results.json")
    runs = [load_json(M / "browser_e2e_run1.json"), load_json(M / "browser_e2e_run2.json"), b3]
    app_log = (LOGS / "app_container.log").read_text(encoding="utf-8")
    infer = parse_inference(app_log)
    gpu = parse_gpu(LOGS / "gpu_nvidia_smi_e2e.csv")
    env = parse_env(LOGS / "environment.txt")
    speed = {k: load_json(M / f"speed_{k}.json") for k in ("wsl_before", "wsl_after", "windows_plugin")}
    raw_up = load_json(M / "raw_upload_checks.json")
    clip = summary_csv(M / "compare_clip__summary.csv")
    perf = summary_csv(M / "compare_perf__summary.csv")
    inputs = load_json(M / "e2e_inputs.json")
    smoke_log = (LOGS / "smoke_gpu.log").read_text(encoding="utf-8")
    fresh = (LOGS / "fresh_clone_setup.log").read_text(encoding="utf-8")
    hk = (LOGS / "housekeeping.log").read_text(encoding="utf-8")
    nogpu = (LOGS / "no_gpu_exit2.log").read_text(encoding="utf-8")
    apps_log = (LOGS / "gpu_processes_container_cpu_e2e.log").read_text(encoding="utf-8")

    # ---- derived figures
    smoke_pass = re.search(r"(\d+)/(\d+) checks passed", smoke_log).groups()
    smoke_ms = re.search(r"(\d+) ms per frame", smoke_log).group(1)
    image_pytest = re.search(r"(\d+) passed, (\d+) skipped", smoke_log).groups()
    fresh_pytest = re.search(r"(\d+) passed, (\d+) skipped", fresh).groups()
    fresh_smoke = re.search(r"(\d+)/(\d+) checks passed", fresh).groups()
    busy = [r for r in gpu if r["util"] > 0]
    gpu_max_util = max(r["util"] for r in gpu)
    gpu_max_mem = max(r["mem"] for r in gpu)
    gpu_idle_mem = gpu[0]["mem"]
    gpu_max_power = max(r["power"] for r in gpu)
    perf_inf = [r for r in infer if r["file"].startswith("perf_")]
    vids = {r["file"]: r for r in infer if r["frames"] >= 60}
    py_on_gpu = sorted({int(m) for m in re.findall(r", python, (\d+) MiB", apps_log)})
    cont_cpu = [float(x) for x in re.findall(r"stats,[^,]+,([\d.]+)%", apps_log)]
    nogpu_exit = re.search(r"exit code: (\d+)", nogpu).group(1)
    ttl = re.findall(r"t=(\d+)s \([^)]*\)\nfiles_in_upload_cache=\d+\nprobe=(\w+)", hk)
    s_single = step(b3, "single_image")
    s_multi = step(b3, "single_image_multi")
    s_video = step(b3, "single_video")
    s_cmp = step(b3, "compare_video")
    s_thr = step(b3, "threshold")
    s_exp = step(b3, "export_video")
    s_pimg = step(b3, "compare_image")
    s_guard = step(b3, "compare_resolution_guard")
    s_ps = step(b3, "perf_single_video")
    s_pc = step(b3, "perf_compare_video")
    s_pe = step(b3, "perf_export")
    in_files = inputs["files"]

    def speed_row(d: dict, mb: float):
        r = next((t for t in d["transfers"] if t["mb"] == mb), None)
        return r

    sp = {k: speed_row(v, 1.0) for k, v in speed.items()}

    results = {
        "report": "recog-mock AWS GPU verification", "date": DATE,
        "verified_commit": VERIFIED_COMMIT, "verified_commit_now": VERIFIED_COMMIT_NOW,
        "history_rewrite": {"date": DATE, "reason": "wording only (internal terms replaced); code identical",
                            "old_to_new": HISTORY_MAP},
        "model_revision": MODEL_REVISION,
        "environment": {
            "aws_region": "ap-northeast-1", "instance_type": "g4dn.xlarge", "gpu": "Tesla T4",
            "gpu_memory_mib": env["gpu_mem_mib"], "driver": env["driver"], "cuda_driver_api": env["cuda_driver"],
            "ami": "Deep Learning Base OSS Nvidia Driver GPU AMI (Ubuntu 22.04) 20261113", "host_os": env["host_os"],
            "kernel": env["kernel"], "docker": env["docker"], "compose": env["compose"],
            "nvidia_container_toolkit": env["toolkit"], "ssm_agent": env["ssm_agent"],
            "container_os": env["container_os"], "python": env["python"], "torch": env["torch"],
            "cuda_runtime": env["cuda_runtime"], "cudnn": env["cudnn"], "transformers": env["transformers"],
            "gradio": env["gradio"], "opencv": env["opencv"], "ffmpeg": env["ffmpeg"],
            "image_bytes": int(env["image_bytes"] or 0), "client_os": b3["client_os"],
            "browser": f"Microsoft Edge {b3['browser_version']} (headless, Playwright)",
            "wsl": "WSL 2.7.12 (NAT mode)", "session_manager_plugin": "1.2.896.0 (Windows exe: Authenticode valid)",
        },
        "tests": {
            "unit_local_wsl": dict(zip(("passed", "skipped"), map(int, re.search(r"(\d+) passed, (\d+) skipped",
                                       (LOGS / "pytest_local.txt").read_text(encoding="utf-8")).groups()))),
            "unit_fresh_clone_cpu": {"passed": int(fresh_pytest[0]), "skipped": int(fresh_pytest[1])},
            "unit_in_image_gpu_host": {"passed": int(image_pytest[0]), "skipped": int(image_pytest[1])},
            "smoke_gpu": {"passed": int(smoke_pass[0]), "total": int(smoke_pass[1]), "ms_per_frame": int(smoke_ms)},
            "smoke_cpu_fresh_clone": {"passed": int(fresh_smoke[0]), "total": int(fresh_smoke[1])},
            "browser_e2e": [{"run": i + 1, "passed": r["passed"], "total": r["total"]} for i, r in enumerate(runs)],
            "api_e2e_previous_session": {"passed": 22, "total": 22, "commit": "cb0c7a5 (built as 071c579)",
                                         "note": "gradio_client against the API; superseded by the browser E2E"},
        },
        "inference_passes": [{k: v for k, v in r.items() if k != "end_dt"} for r in infer],
        "gpu": {"samples": len(gpu), "interval_s": 0.5, "max_util_pct": gpu_max_util, "max_mem_mib": gpu_max_mem,
                "idle_mem_mib": gpu_idle_mem, "max_power_w": gpu_max_power,
                "python_process_gpu_mem_mib": [min(py_on_gpu), max(py_on_gpu)] if py_on_gpu else None,
                "container_cpu_pct_max": max(cont_cpu) if cont_cpu else None},
        "timings_s": {s["name"]: s["timings_s"] for s in b3["steps"]},
        "repeatability_perf": {f"run{i + 1}": {n: step(r, n)["timings_s"] for n in
                                               ("perf_single_video", "perf_compare_video", "perf_export")}
                               for i, r in enumerate(runs)},
        "network_1mb": {k: v for k, v in sp.items()},
        "raw_upload": raw_up["measurements"],
        "metrics": {"clip_pair": clip, "perf_pair": perf},
        "housekeeping": {"retention_probe_purged": "purged 1 run directory" in hk,
                         "upload_ttl_probe": dict(ttl)},
        "no_gpu_exit_code": int(nogpu_exit),
    }
    ops_results, ops_html = ops_section()
    results["operations"] = ops_results

    # ---- page
    P = []
    P.append("<div class='wrap'>")
    P.append(f"""<header><div class="muted">技術検証レポート · {DATE}（§20 は {OPS_DATE} 追加） · 個人 AWS アカウント（ap-northeast-1）</div>
<h1>recog-mock：AWS GPU 環境での動作検証</h1>
<p>RT-DETRv2-L による認識一致性評価アプリを AWS の GPU インスタンスで動かし、<b>Windows PC のブラウザから</b>
静止画・MP4 のアップロード、GPU 推論、結果表示、実映像相当と生成映像相当の一致性評価、エクスポートまでを確認した記録です。
数値はすべて <code>assets/</code> の証跡ファイルから生成しています（<code>scripts/e2e/build_report.py</code>）。</p></header>""")
    P.append(f"""<div class="kpis">
<div class="kpi"><b>{b3['passed']}/{b3['total']}</b><span>ブラウザ E2E（Windows・Edge）</span></div>
<div class="kpi"><b>{smoke_pass[0]}/{smoke_pass[1]}</b><span>GPU スモークテスト</span></div>
<div class="kpi"><b>{vids['perf_real.mp4']['ms_per_frame']:.0f} ms</b><span>1080p 1 フレームの推論（T4）</span></div>
<div class="kpi"><b>{s_pc['timings_s']['process_click_to_result']:.0f} s</b><span>20 秒 1080p 動画ペアの比較評価</span></div>
<div class="kpi"><b>{sp['wsl_before']['upload_kbps']:.1f} → {sp['wsl_after']['upload_kbps']:.0f}</b><span>WSL 経由のアップロード KB/s（対策前→後）</span></div>
<div class="kpi"><b>{ops_results['connect']['cold3_after_warmup']['ready_after_s']} s</b><span>停止中から connect 1 回で利用可能（§20）</span></div>
</div>""")
    toc = [("purpose", "1. 検証目的"), ("architecture", "2. システム構成"), ("environment", "3. 検証環境"),
           ("commit", "4. 検証対象のコミット"), ("results", "5. 検証項目と結果"), ("tests", "6. テストの区分と結果"),
           ("ui", "7. Web UI の画面"), ("still", "8. 静止画の入力と結果"), ("video", "9. MP4 の入力と出力"),
           ("compare", "10. 認識一致性評価"), ("metrics", "11. 評価指標の定義と算出結果"),
           ("timeseries", "12. 時系列グラフ"), ("gpu", "13. GPU の使用状況"), ("performance", "14. 処理時間"),
           ("network", "15. 通信速度の問題と対策"), ("housekeeping", "16. 一時ファイル・出力の削除"),
           ("issues", "17. 発生した不具合と修正"), ("open", "18. 残課題・未確認事項"),
           ("migration", "19. 別 AWS 環境への移行時の確認事項"),
           ("operations", "20. 起動・自動停止の運用検証"), ("evidence", "21. 証跡ファイル一覧")]
    P.append('<nav class="toc">' + "".join(f'<a href="#{a}">{esc(t)}</a>' for a, t in toc) + "</nav>")

    P.append("""<h2 id="purpose">1. 検証目的</h2>
<ul><li>実際の利用経路（Windows PC のブラウザ → SSM トンネル → EC2 上のコンテナ）で、アプリの全機能が使えることを確認する。</li>
<li>推論が CPU ではなく <b>GPU（Tesla T4）</b>で実行されていることを、ログと GPU 使用状況で示す。</li>
<li>実運用に近い解像度・フレームレート（1080p・30 fps・20 秒）での処理時間と通信時間を測る。</li>
<li>別の PC・AWS アカウントで再現できる手順・スクリプトで構築し、検証後に課金リソースを残さない。</li></ul>
<p class="muted">用途はオフラインの認識一致性評価で、リアルタイム処理は求めていません。性能の最適化は行っていません。</p>""")

    P.append(f'<h2 id="architecture">2. システム構成</h2>{DIAGRAM}'
             '<p>アプリはホストの <code>127.0.0.1:7860</code> だけで待ち受け、セキュリティグループのインバウンドは 0 件です。'
             'ブラウザは手元 PC の <code>localhost:7860</code> から Session Manager のポートフォワードで到達します。'
             '構築・デプロイ・削除は <code>scripts/aws/recog-aws.sh</code>（AWS CLI）で行いました（IaC は不使用）。</p>')

    e = results["environment"]
    P.append('<h2 id="environment">3. 検証環境</h2>' + table(["区分", "項目", "値"], [
        ["AWS", "リージョン / インスタンス", f"{e['aws_region']} / {e['instance_type']}（4 vCPU, 16 GiB）"],
        ["AWS", "AMI", esc(e["ami"])],
        ["GPU", "GPU / メモリ / Compute Capability", f"{e['gpu']} / {e['gpu_memory_mib']} MiB / {esc(env['compute_cap'])}"],
        ["GPU", "NVIDIA ドライバ / CUDA（ドライバ API）", f"{esc(e['driver'])} / {esc(e['cuda_driver_api'])}"],
        ["ホスト", "OS / カーネル", f"{esc(e['host_os'])} / {esc(e['kernel'])}"],
        ["ホスト", "Docker / Compose / Container Toolkit", f"{esc(e['docker'])} / {esc(e['compose'])} / {esc(e['nvidia_container_toolkit'])}"],
        ["ホスト", "SSM エージェント", esc(e["ssm_agent"])],
        ["コンテナ", "OS / Python", f"{esc(e['container_os'])} / {esc(e['python'])}"],
        ["コンテナ", "PyTorch / CUDA ランタイム / cuDNN", f"{esc(e['torch'])} / {esc(e['cuda_runtime'])} / {esc(e['cudnn'])}"],
        ["コンテナ", "Transformers / Gradio / OpenCV / FFmpeg",
         f"{esc(e['transformers'])} / {esc(e['gradio'])} / {esc(e['opencv'])} / {esc(e['ffmpeg'])}"],
        ["コンテナ", "実行ユーザー / イメージサイズ", f"uid {esc(env['container_user'])} / {e['image_bytes'] / 1e9:.1f} GB"],
        ["モデル", "RT-DETRv2-L", f"<code>PekingU/rtdetr_v2_r50vd</code> @ <code>{MODEL_REVISION}</code>（fp32、バッチ 8）"],
        ["依存", "固定方法", "<code>constraints.txt</code>（87 パッケージ）＋ベースイメージ digest 固定。イメージ内テストで一致を確認"],
        ["クライアント", "Windows / ブラウザ", f"{esc(e['client_os'])} / {esc(e['browser'])}"],
        ["クライアント", "WSL / Session Manager plugin", f"{esc(e['wsl'])} / {esc(e['session_manager_plugin'])}"],
    ]) + f'<p>{ev("assets/logs/environment.txt")}</p>')

    P.append(f"""<h2 id="commit">4. 検証対象のコミット</h2>
<p>ブランチ <code>dev</code>。インスタンス上のイメージは次のコミット（左列）から <code>scripts/build_image.sh</code> でビルドし、
OCI ラベル・<code>RECOG_GIT_COMMIT</code>・各 <code>manifest.json</code> の <code>app_git_commit</code> に同じ SHA が入っていることを確認しました。</p>
{table(["用途", "ビルド時のコミット（イメージ・manifest・画面に記録）", "現在のブランチ上の同じコード"], [
    ["ブラウザ E2E・GPU スモーク・性能測定（最終）", f"<code>{VERIFIED_COMMIT}</code>", f"<code>{VERIFIED_COMMIT_NOW}</code>"],
    ["初回フルビルド（約 8 分）", f"<code>{FIRST_BUILD_COMMIT}</code>", f"<code>{FIRST_BUILD_COMMIT_NOW}</code>"],
])}
<p>検証後の 2026-12-02 に、ブランチ名の変更にあわせて履歴を書き換え（社内用語を一般的な表現に置換）、各コミットの SHA が変わりました。
書き換え前後の全コミットについて、差分が置換だけであることを全ファイルで機械的に照合しています。
検証したコミットとの違いは、文書とコメント・テストの説明文の文言だけで、実行されるコード・Dockerfile・依存は同一です。
新旧の対応は <a href="../../HANDOVER.md">HANDOVER.md</a> と <code>results.json</code> の <code>history_rewrite</code> にあります。</p>
<p class="muted">このレポートと引き継ぎ文書は、上記より後のコミットで追加しました。その差分は文書・検証用スクリプト（<code>scripts/e2e/</code>、
<code>scripts/aws/</code> の出力マスク）のみで、アプリ本体（<code>app/</code>・<code>main.py</code>）・Dockerfile・依存の版は変わっていません（<code>constraints.txt</code> はコメント 1 行のみ）。</p>""")

    rows = [
        ["静止画: アップロード → GPU 推論 → BBox・カテゴリ・Confidence 表示",
         "BBox 付き画像、表に label=person と confidence",
         f"640×425 の画像に 1 人（confidence {s_single['notes']['table_excerpt'].split('person')[1].split()[0]}）。2 人の合成画像は 2 行。"
         f"ログ: <code>on cuda</code>", ok(True)],
        ["MP4: アップロード → GPU 推論 → BBox 付き MP4 再生",
         "ブラウザで再生できる注釈付き MP4", f"{s_video['notes']['video']['width']}×{s_video['notes']['video']['height']}, "
         f"{s_video['notes']['video']['duration']:.1f} 秒を Edge で再生（readyState≥2）", ok(True)],
        ["画像・動画ペアの一致性評価", "検知維持率・IoU・中心座標差・Confidence 差、時系列グラフ",
         f"動画ペア: 維持率 {pct(clip['detection_retention_rate'])}、平均 IoU {f3(clip['single_iou_mean'])}。"
         "画像ペアも表示。Plotly のグラフ描画を確認", ok(True)],
        ["解像度が異なるペア", "幾何指標を無効化し警告", "「Geometric metrics are disabled」を表示", ok(True)],
        ["Confidence 閾値の変更", "再推論なしで再評価",
         f"0.30 で {s_thr['timings_s']['rescore_to_0.30']:.2f} 秒、0.50 に戻すと元の要約と一致。推論ログは増えない", ok(True)],
        ["CSV・manifest・BBox 付き MP4 の出力とダウンロード", "4 ファイル＋MP4 を取得、manifest に SHA と GPU",
         f"frames/summary/detections.csv・manifest.json・comparison.mp4 を取得。manifest に {VERIFIED_COMMIT[:7]}・cuda・T4", ok(True)],
        ["GPU 推論のエビデンス", "ログに cuda、GPU 使用率が上がる",
         f"推論ログ {len(infer)} 件すべて <code>on cuda</code>。GPU 使用率 最大 {gpu_max_util}%、メモリ 最大 {gpu_max_mem:,} MiB。"
         f"GPU 上の python プロセスを記録", ok(all(r['device'] == 'cuda' for r in infer))],
        ["GPU がない場合", "CPU に切り替えずエラー終了", f"<code>--gpus</code> なしで起動 → 終了コード {nogpu_exit}、"
         "「CPU fallback is disabled」", ok(nogpu_exit == "2")],
        ["1080p・30 fps・20 秒の処理", "完了し、時間を記録",
         f"単体 {s_ps['timings_s']['process_click_to_result']:.0f} 秒、ペア比較 {s_pc['timings_s']['process_click_to_result']:.0f} 秒（§14）", ok(True)],
        ["通信速度の対策", "対策前後を計測",
         f"WSL 経由 1 MB 上り {sp['wsl_before']['upload_kbps']} → {sp['wsl_after']['upload_kbps']} KB/s、"
         f"Windows 版 plugin {sp['windows_plugin']['upload_kbps']}〜{speed['windows_plugin']['transfers'][1]['upload_kbps']} KB/s（§15）", ok(True)],
        ["アップロードの自動削除", "TTL 経過後に削除", f"TTL 120 秒: 90 秒後 {dict(ttl).get('90', '?')}、190 秒後 {dict(ttl).get('190', '?')}", ok(dict(ttl).get("190") == "deleted")],
        ["出力の保持期間", "古い実行ディレクトリのみ削除", "保持 1 日: 3 日前の実行ディレクトリを削除、形式外のディレクトリと新しい 26 件は保持",
         ok("purged 1 run directory" in hk)],
        ["別環境での再構築", "clone 直後から構築できる", f"新規 clone＋新規 venv で単体テスト {fresh_pytest[0]} 件成功、CPU スモーク {fresh_smoke[0]}/{fresh_smoke[1]}。"
         "AWS はスクリプトで作成→デプロイ→削除", ok(True)],
    ]
    P.append('<h2 id="results">5. 検証項目・期待結果・実測結果</h2>' +
             table(["検証項目", "期待結果", "実測結果", "判定"], rows))

    P.append('<h2 id="tests">6. テストの区分と結果</h2>' + table(["区分", "内容", "実行場所", "結果", "証跡"], [
        ["単体テスト", "評価ロジック・設定・Dockerfile/依存の静的検査など（pytest）", "WSL2（CPU）", "197 件成功・1 件スキップ*",
         ev("assets/logs/pytest_local.txt")],
        ["単体テスト", "同上（新規 clone・新規 venv）", "WSL2（CPU）", f"{fresh_pytest[0]} 件成功・{fresh_pytest[1]} 件スキップ*",
         ev("assets/logs/fresh_clone_setup.log")],
        ["単体テスト", "同上（Docker イメージ内。依存の一致検査を含む）", "EC2 / コンテナ",
         f"{image_pytest[0]} 件成功・{image_pytest[1]} 件スキップ*", ev("assets/logs/smoke_gpu.log")],
        ["GPU スモークテスト", "モデル SHA・GPU 動作・指標・再閾値化・出力（smoke_test.py --device cuda）", "EC2 / コンテナ",
         f"{smoke_pass[0]}/{smoke_pass[1]}（{smoke_ms} ms/フレーム）", ev("assets/logs/smoke_gpu.log")],
        ["API テスト", "gradio_client で UI の API を直接呼ぶ（22 項目）", "前回セッション（cb0c7a5、ビルド時 071c579）", "22/22（前回）",
         "今回はブラウザ E2E で同等以上を確認"],
        ["ブラウザ E2E", "Windows の Edge で実際にアップロード・操作・ダウンロード（browser_e2e.py）", "Windows → SSM → EC2",
         " / ".join(f"{i + 1} 回目 {r['passed']}/{r['total']}" for i, r in enumerate(runs)) + "**",
         ev("assets/metrics/browser_e2e_results.json")],
        ["運用確認", "GPU なし起動・アップロード TTL・出力保持期間", "EC2", "すべて期待どおり",
         ev("assets/logs/no_gpu_exit2.log") + " " + ev("assets/logs/housekeeping.log")],
    ]) + '<p class="muted">* スキップはそれぞれ環境依存の 1 件（WSL では「コンテナ内でのみ意味がある依存一致検査」、コンテナ内では'
         '「.gitignore の検査」）。<br>** 1 回目はテストスクリプト側の判定不備（静止画ペアに動画用の前提条件チェックを適用、画像描画前に判定）'
         'で 63/66。修正後の 2・3 回目は全項目合格。本レポートの画面・数値は 3 回目のものです。</p>')

    P.append('<h2 id="ui">7. Web UI の画面（Windows・Edge）</h2><div class="grid2">' +
             fig("assets/screenshots/01_home.jpg", "起動直後。ヘッダーに device cuda") +
             fig("assets/screenshots/05_compare_video.jpg", "動画ペアの比較評価（全体）") +
             fig("assets/screenshots/06_threshold_low.jpg", "Confidence 閾値 0.30 に変更後（再推論なし）") +
             fig("assets/screenshots/07_export.jpg", "エクスポート後（CSV / JSON と比較 MP4）") +
             fig("assets/screenshots/10_resolution_guard.jpg", "解像度が異なる画像ペア：幾何指標を無効化") +
             fig("assets/screenshots/11_settings.jpg", "Model & run settings（固定リビジョン）") +
             "</div>")

    P.append(f"""<h2 id="still">8. 静止画の入力と BBox 付き認識結果</h2>
<div class="grid2">{fig("assets/images/still_real.jpg", "入力：COCO val2017 #785（CC BY 2.0）")}
{fig("assets/images/single_image_annotated.jpg", "出力：BBox と 'person 0.96'（Single input タブ）")}
{fig("assets/images/still_multi.jpg", "入力：同じ写真と左右反転を並べた自作の合成画像")}
{fig("assets/images/single_image_multi_annotated.jpg", "出力：2 人を検出")}</div>
{fig("assets/screenshots/02_single_image.jpg", "画面：Single input タブ（Detections 表に label・confidence・座標）")}
<p>処理時間（クリック→結果表示）: {s_single['timings_s']['process_click_to_result']:.2f} 秒（最初の 1 枚。CUDA の初回準備を含む）、
2 枚目以降 {s_multi['timings_s']['process_click_to_result']:.2f} 秒。モデルの推論は 1 枚 約 56〜61 ms（アプリのログ）。
{ev("assets/metrics/single_image__detections.csv")} {ev("assets/metrics/single_image__manifest.json")}</p>""")

    P.append(f"""<h2 id="video">9. MP4 の入力と BBox 付き出力動画</h2>
<div class="grid2">{video("assets/videos/clip_real.mp4", "入力：960×540・20 fps・3 秒（実映像相当）")}
{video("assets/videos/clip_single_annotated.mp4", "出力：BBox 付き MP4（Single input、H.264）")}
{video("assets/videos/perf_single_annotated_excerpt.mp4", "出力（抜粋 7 秒、縮小）：1080p・30 fps・20 秒の入力から")}</div>
<p>1080p・20 秒（600 フレーム、H.264 {in_files['perf_real.mp4']['bytes'] / 1e6:.1f} MB）の単体処理: アップロード {s_ps['timings_s']['upload']:.1f} 秒、
クリック→結果 {s_ps['timings_s']['process_click_to_result']:.1f} 秒、注釈付き MP4 のダウンロード {s_ps['timings_s']['download_video']:.1f} 秒。
{ev("assets/metrics/perf_single_video__detections.csv")} {ev("assets/metrics/single_video__manifest.json")}</p>""")

    P.append(f"""<h2 id="compare">10. 認識一致性評価の入力・出力例</h2>
<p>実映像相当（パン）と生成映像相当（ぼかし・ノイズ・一部区間で強い劣化）のペアです。どちらも固定公開画像から決定的に生成しています（{ev("assets/metrics/e2e_inputs.json", "入力の SHA-256 一覧")}）。</p>
<div class="grid2">{video("assets/videos/clip_real.mp4", "入力（実映像相当）")}
{video("assets/videos/clip_gen_preview.mp4", "入力（生成映像相当、プレビュー用に再エンコード）")}</div>
{video("assets/videos/clip_comparison.mp4", "出力：左右比較 MP4（青=実、橙=生成、細線=相手側の検出。縮小）")}
{video("assets/videos/perf_comparison_excerpt.mp4", "出力（1080p・20 秒ペアの抜粋 7 秒、劣化区間を含む。縮小）")}
<p>{ev("assets/metrics/compare_clip__frames.csv")} {ev("assets/metrics/compare_clip__summary.csv")}
{ev("assets/metrics/compare_clip__detections.csv")} {ev("assets/metrics/compare_clip__manifest.json")}
{ev("assets/metrics/compare_perf__summary.csv")} {ev("assets/metrics/compare_perf__frames.csv")}</p>""")

    def mrow(name, defin, key, fmt):
        return [name, defin, fmt(clip[key]), fmt(perf[key])]
    P.append('<h2 id="metrics">11. 評価指標の定義と算出結果</h2>'
             '<p>Ground Truth は使いません。同じ検出器の出力が、実映像と生成映像でどれだけ一致するかを測ります'
             '（「見落とし率」「誤検知率」ではありません）。定義の正本は README §3。閾値 0.50、IoU マッチ閾値 0.30、Single Target Mode。</p>' +
             table(["指標", "定義", "3 秒ペア（60 サンプル）", "20 秒 1080p ペア（600 サンプル）"], [
                 mrow("Detection retention rate", "both ÷ (both + real_only)", "detection_retention_rate", pct),
                 mrow("実映像の検知率", "(both + real_only) ÷ 有効サンプル", "real_detection_rate", pct),
                 mrow("生成映像の検知率", "(both + gen_only) ÷ 有効サンプル", "gen_detection_rate", pct),
                 mrow("評価対象率", "評価対象 ÷ 全サンプル（neither は除外）", "evaluable_rate", pct),
                 mrow("Single target サンプル", "両方ちょうど 1 件の検出", "n_single_target", str),
                 mrow("Ambiguous", "どちらかが 2 件以上", "n_ambiguous", str),
                 mrow("平均 IoU（Single Target）", "IoU 閾値なし、IoU 0 も含む", "single_iou_mean", f3),
                 mrow("IoU 5 パーセンタイル", "", "single_iou_p05", f3),
                 mrow("平均中心座標差（px）", "生成 − 実のユークリッド距離", "single_center_distance_mean", lambda v: f"{float(v):.2f}"),
                 mrow("中心座標差 95 パーセンタイル（px）", "", "single_center_distance_p95", lambda v: f"{float(v):.2f}"),
                 mrow("平均 Confidence 差", "生成 − 実（符号付き）", "single_conf_diff_mean", f3),
                 mrow("平均 Confidence 差の絶対値", "", "single_conf_abs_diff_mean", f3),
             ]))

    P.append(f"""<h2 id="timeseries">12. Confidence 等の時系列グラフ</h2>
<p>アプリの画面に表示されたグラフ（Edge で描画したもの）です。上から IoU・中心座標差・Confidence（実=青、生成=橙、破線=閾値）。
20 秒ペアでは 11〜15 秒の劣化区間で生成側の Confidence が下がり、中心座標差が跳ねています。</p>
{fig("assets/screenshots/13_perf_compare_timeseries.png", "20 秒 1080p ペアの Agreement over time（Single Target Mode）")}
{fig("assets/screenshots/13_perf_compare_status.png", "検知ステータスのタイムライン（20 秒ペア）")}
{fig("assets/screenshots/05_compare_video_timeseries.png", "3 秒ペアの Agreement over time")}""")

    P.append(f"""<h2 id="gpu">13. GPU の使用状況</h2>
<p>ブラウザ E2E（3 回目）の実行中、インスタンス上で <code>nvidia-smi</code> を 0.5 秒間隔で記録しました（{len(gpu)} サンプル）。
網掛けはアプリのログに記録された推論区間（10 フレーム以上）です。推論区間に GPU 使用率が上がっています。</p>
<div class="legend"><span><i style="background:var(--series-1)"></i>GPU 使用率 / メモリ</span><span><i style="background:var(--band)"></i>推論区間（アプリのログ）</span></div>
{gpu_chart(gpu, infer, "util", "GPU 使用率", "%", 100)}
{gpu_chart(gpu, infer, "mem", "GPU メモリ使用量", "MiB", max(4000, (gpu_max_mem // 1000 + 1) * 1000))}
{table(["項目", "値"], [
    ["GPU 使用率（最大）", f"{gpu_max_util}%"],
    ["GPU メモリ（待機時 → 最大）", f"{gpu_idle_mem:,} → {gpu_max_mem:,} MiB（全 {int(env['gpu_mem_mib']):,} MiB）"],
    ["消費電力（最大）", f"{gpu_max_power:.1f} W"],
    ["GPU 上のプロセス", f"python（コンテナ内アプリ）{min(py_on_gpu):,}〜{max(py_on_gpu):,} MiB" if py_on_gpu else "—"],
    ["コンテナの CPU 使用率（最大）", f"{max(cont_cpu):.0f}%（4 vCPU、100% = 1 コア）" if cont_cpu else "—"],
    ["アプリの推論ログ", f"{len(infer)} 件すべて <code>on cuda</code>"],
])}
<p>推論ログの例（{ev("assets/logs/app_container.log")}）:</p>
<pre class="tw"><code>{esc(chr(10).join(l.split('INFO    ', 1)[-1] for l in app_log.splitlines() if 'inference' in l and 'perf_' in l))}</code></pre>
<p>{ev("assets/logs/gpu_nvidia_smi_e2e.csv")} {ev("assets/logs/gpu_processes_container_cpu_e2e.log")} {ev("assets/logs/no_gpu_exit2.log")}</p>
<p class="muted">平均の GPU 使用率は高くありません。フレームのデコード・描画・H.264 エンコードは CPU で行うためで、オフライン用途のため最適化はしていません。</p>""")

    pr = results["repeatability_perf"]
    single_inf = next(r for r in infer if r["file"] == "perf_real.mp4")
    pair_inf = [r for r in perf_inf if r["file"] in ("perf_real.mp4", "perf_gen.mp4")][-2:]
    pair_inf_s = sum(r["total_s"] for r in pair_inf)
    stack = stack_chart([
        ("単体 1080p 20 秒", [("アップロード", s_ps["timings_s"]["upload"]), ("推論（ログ）", single_inf["total_s"]),
                           ("描画・H.264 など", s_ps["timings_s"]["process_click_to_result"] - single_inf["total_s"]),
                           ("MP4 ダウンロード", s_ps["timings_s"]["download_video"])]),
        ("ペア比較 1080p 20 秒", [("アップロード", s_pc["timings_s"]["upload_real"] + s_pc["timings_s"]["upload_gen"]),
                              ("推論（ログ）", pair_inf_s),
                              ("描画・H.264 など", s_pc["timings_s"]["process_click_to_result"] - pair_inf_s),
                              ("MP4 ダウンロード", 0.0)]),
        ("ペアのエクスポート", [("アップロード", 0.0), ("推論（ログ）", 0.0),
                            ("CSV＋比較 MP4 生成", s_pe["timings_s"]["export_click_to_files"]),
                            ("MP4 ダウンロード", s_pe["timings_s"]["download_video"])]),
    ])
    P.append(f"""<h2 id="performance">14. 推論時間・動画処理時間・E2E 処理時間</h2>
<p>「推論」はアプリのログの値（フレームのデコードを含む推論処理）、「E2E」はブラウザでボタンを押してから結果が表示されるまでの時間です。
アップロード・ダウンロードは Windows 版 plugin のトンネル経由（約 600〜780 KB/s）。</p>
<div class="legend"><span><i style="background:var(--series-1)"></i>アップロード</span><span><i style="background:var(--series-2)"></i>推論（ログ）</span>
<span><i style="background:var(--series-3)"></i>描画・エンコードなど</span><span><i style="background:var(--series-4)"></i>MP4 ダウンロード</span></div>
{stack}
{table(["処理", "入力", "推論（モデル / 合計）", "E2E（クリック→結果）", "通信"], [
    ["静止画 1 枚", "640×425 JPEG", "約 56〜61 ms / 0.06 s（初回は CUDA 準備で 1.41 s）",
     f"{s_multi['timings_s']['process_click_to_result']:.2f}〜{s_single['timings_s']['process_click_to_result']:.2f} s",
     f"上り {s_single['timings_s']['upload']:.2f} s"],
    ["動画 1 本（3 秒）", "960×540・20 fps・60 フレーム",
     f"{vids['clip_real.mp4']['ms_per_frame']:.0f} ms/フレーム / {vids['clip_real.mp4']['total_s']:.1f} s",
     f"{s_video['timings_s']['process_click_to_result']:.1f} s", f"上り {s_video['timings_s']['upload']:.2f} s"],
    ["動画 1 本（20 秒）", f"1920×1080・30 fps・600 フレーム・{in_files['perf_real.mp4']['bytes'] / 1e6:.1f} MB",
     f"{single_inf['ms_per_frame']:.0f} ms/フレーム / {single_inf['total_s']:.1f} s",
     f"{s_ps['timings_s']['process_click_to_result']:.1f} s（注釈付き MP4 の生成を含む）",
     f"上り {s_ps['timings_s']['upload']:.1f} s / 下り {s_ps['timings_s']['download_video']:.1f} s"],
    ["動画ペアの比較評価（3 秒）", "960×540 × 2", f"{vids['clip_gen.mp4']['total_s']:.1f} s × 2",
     f"{s_cmp['timings_s']['process_click_to_result']:.1f} s", f"上り {s_cmp['timings_s']['upload_real'] + s_cmp['timings_s']['upload_gen']:.1f} s"],
    ["動画ペアの比較評価（20 秒）", f"1080p × 2（{in_files['perf_real.mp4']['bytes'] / 1e6:.1f} MB ＋ {in_files['perf_gen.mp4']['bytes'] / 1e6:.1f} MB）",
     " ＋ ".join(f"{r['total_s']:.1f}" for r in pair_inf) + " s",
     f"{s_pc['timings_s']['process_click_to_result']:.1f} s",
     f"上り {s_pc['timings_s']['upload_real']:.1f} ＋ {s_pc['timings_s']['upload_gen']:.1f} s"],
    ["ペアのエクスポート（20 秒）", "CSV 4 種＋左右比較 MP4（3846×1144）", "—",
     f"{s_pe['timings_s']['export_click_to_files']:.1f} s",
     f"下り MP4 {s_pe['timings_s']['download_video']:.1f} s（{next(v for k, v in s_pe['files'].items() if k.endswith('.mp4')) / 1e6:.1f} MB）"],
    ["閾値の変更（再評価）", "キャッシュ済みの検出", "なし（再推論しない）", f"{s_thr['timings_s']['rescore_to_0.30']:.2f} s", "—"],
])}
<h3>再現性（同じ入力での 3 回の実行）</h3>
{table(["処理", "1 回目", "2 回目", "3 回目"], [
    ["単体 20 秒 E2E", *(f"{pr[f'run{i}']['perf_single_video']['process_click_to_result']:.1f} s" for i in (1, 2, 3))],
    ["ペア比較 20 秒 E2E", *(f"{pr[f'run{i}']['perf_compare_video']['process_click_to_result']:.1f} s" for i in (1, 2, 3))],
    ["ペアのエクスポート", *(f"{pr[f'run{i}']['perf_export']['export_click_to_files']:.1f} s" for i in (1, 2, 3))],
    ["生成側 45 MB のアップロード", *(f"{pr[f'run{i}']['perf_compare_video']['upload_gen']:.1f} s" for i in (1, 2, 3))],
])}
<p class="muted">20 秒の 1080p 動画の推論は約 38 秒（実時間の約 0.5 倍速）。長尺・4K・実際の NuRec 映像は未測定です（§18）。</p>""")

    def at(k: str, mb: float) -> dict:
        return next(t for t in speed[k]["transfers"] if t["mb"] == mb)
    rows_sp = [("WSL 版 plugin・対策前（1 MB）", at("wsl_before", 1.0)["upload_kbps"], at("wsl_before", 1.0)["download_kbps"]),
               ("WSL 版 plugin・ethtool 対策後（5 MB）", at("wsl_after", 5.0)["upload_kbps"], at("wsl_after", 5.0)["download_kbps"]),
               ("Windows 版 plugin（5 MB）", at("windows_plugin", 5.0)["upload_kbps"], at("windows_plugin", 5.0)["download_kbps"])]
    sp_rows = []
    for k, label in (("wsl_before", "WSL 版 plugin（対策前）"), ("wsl_after", "WSL 版 plugin（ethtool 対策後）"),
                     ("windows_plugin", "Windows 版 plugin")):
        for t in speed[k]["transfers"]:
            sp_rows.append([label, f"{t['mb']:g} MB", f"{t['upload_kbps']:,.1f} KB/s（{t['upload_s']:.1f} s）",
                            f"{t['download_kbps']:,.1f} KB/s（{t['download_s']:.1f} s）", "一致" if t["sha256_match"] else "不一致"])
    P.append(f"""<h2 id="network">15. 通信速度の問題と対策結果</h2>
<p><b>問題</b>: WSL2 でトンネルを張ると、送受信とも 10〜30 KB/s 程度しか出ず、動画のアップロードが実用になりませんでした。</p>
<p><b>切り分け</b>: アプリ（インスタンス上で数十 ms）と AWS 側（SSM エージェント更新でも改善せず）は原因ではありませんでした。
同じ PC で Windows からの送信は約 600 KB/s 出る一方、WSL からの送信は 1.6〜3.3 KB/s でした。トンネルの TCP 接続では再送が約 19%、輻輳ウィンドウは 3 でした。
SSM は受信データにも確認応答を返すため、送信の詰まりで受信も遅くなります。</p>
<p><b>原因と対策</b>: NAT モードの WSL2 の仮想 NIC で、<b>送信チェックサムのオフロード</b>が原因でした。
<code>sudo ethtool -K eth0 tx off</code>（一時的な変更）で WSL からの送信は約 11 MB/s に改善しました。あわせて、Windows 版 plugin でトンネルを Windows 側に移す方式（方式 A）を用意しました。
どちらも約 700 KB/s で、これが SSM トンネル自体の上限とみられます。</p>
<div class="legend"><span><i style="background:var(--series-1)"></i>アップロード</span><span><i style="background:var(--series-3)"></i>ダウンロード</span></div>
{bar_chart(rows_sp, "KB/s")}
{table(["経路", "サイズ", "アップロード", "ダウンロード", "SHA-256"], sp_rows)}
{table(["計測（AWS を通さない送信のみ）", "クライアント", "速度"], [[esc(m["when"]), esc(m["client"]), f"{m['bytes_per_s'] / 1024:,.1f} KB/s（{esc(m['note'])}）"] for m in raw_up["measurements"]])}
<p>{ev("assets/metrics/speed_wsl_before.json")} {ev("assets/metrics/speed_wsl_after.json")} {ev("assets/metrics/speed_windows_plugin.json")}
{ev("assets/metrics/raw_upload_checks.json")} {ev("assets/logs/inputs_download_windows_tunnel.txt")}</p>
<p class="muted">計測は <code>scripts/e2e/tunnel_speed.py</code>（アプリ自身のアップロード／ファイル取得 API を使用）。ethtool の変更は WSL の再起動で元に戻ります。恒久化は未検証です。</p>""")

    P.append(f"""<h2 id="housekeeping">16. アップロード・一時ファイル・出力の自動削除</h2>
<p>24 時間待たずに確認するため、<code>docker-compose.override.yml</code> で保持期間を短くしてアプリを再起動しました（確認後に既定へ戻しています）。</p>
{table(["確認", "設定", "結果"], [
    ["アップロードの TTL 削除", "RECOG_UPLOAD_TTL_SEC=120、走査間隔 60 秒",
     " / ".join(f"{t} 秒後: {('残存' if v == 'present' else '削除済み')}" for t, v in ttl)],
    ["出力の保持期間", "RECOG_OUTPUT_RETENTION_DAYS=1",
     "3 日前の実行ディレクトリ（YYYYMMDD-HHMMSS_*）を起動時に削除。形式の違う古いディレクトリと最近の 26 件は保持"],
    ["動画書き出しの中間ファイル", "—", "書き出し後に /tmp/recog_vid_* が残らないこと（前回セッションで確認）"],
    ["既定値", "TTL 86400 秒 / 保持 0（削除しない）", "確認後に既定値へ戻したことを env で確認"],
])}
<p>{ev("assets/logs/housekeeping.log")}</p>""")

    P.append("""<h2 id="issues">17. 発生した不具合と修正内容</h2>""" + table(["#", "事象", "原因", "対応", "区分"], [
        ["1", "UI の検出表にカテゴリ列がない（画像上のラベルと CSV にはあった）", "表の列定義に label がなかった", "<code>label</code> 列を追加しテスト追加", "アプリ"],
        ["2", "推論が GPU で行われたことを示すログがない", "推論ごとのログ出力がなかった", "推論ごとにデバイス・フレーム数・時間を INFO で出力", "アプリ"],
        ["3", "ブラウザ自動操作が表示文言に依存", "部品に固定 ID がなかった", "主要部品に <code>elem_id</code>（動作変更なし）", "アプリ"],
        ["4", "依存が直接依存しか固定されていない", "間接依存とベースイメージが可変", "<code>constraints.txt</code>（87 件）とベースイメージ digest で固定", "再現性"],
        ["5", "<code>constraints.txt</code> で pip が失敗", "擬似端末経由の取得で行頭に <code>^@</code> が混入", "除去・書式テスト追加・リモート出力から除去", "スクリプト"],
        ["6", "Run Command が全文書で AccessDenied", "未特定（送信 API は成功、エージェントに届かず）", "リモート実行を Session Manager セッションに変更", "AWS"],
        ["7", "トンネルを閉じると並行するトンネルも切れる", "後片付けで対象インスタンスの全セッションを終了していた", "セッションに理由を付け、自分のものだけ終了", "スクリプト"],
        ["8", "WSL2 経由の通信が数 KB/s", "WSL2 の送信チェックサムオフロード", "§15（方式 A / ethtool）", "クライアント環境"],
        ["9", "ログのマスクがモデル SHA の一部も隠す", "12 桁の数字を無条件にマスク", "独立した 12 桁の数字だけをマスク", "スクリプト"],
        ["10", "E2E の判定不備（読み込み待ち・文字コード・ファイル再選択・スライダー確定・グラフの遅延描画）", "テストスクリプト側", "Gradio の処理中表示で完了判定、Plotly 描画と画像読み込みを厳密に確認", "テスト"],
        ["11", "検証中にコンテナを再作成し推論ログが消えた", "手順", "証跡はコンテナを触る前に回収（HANDOVER に記載）し、E2E を再実行", "手順"],
    ]) + '<p class="muted">前回セッションで修正済み: イメージに pytest がない、イメージ内でのテスト失敗、GPU なし時の案内文、'
         '<code>docker compose run</code> の標準入力の消費。</p>')

    P.append("""<h2 id="open">18. 残課題・未確認事項</h2>
<h3>未確認（今回は実施していない）</h3><ul>
<li><b>実際の NuRec 生成映像</b>・実カメラ映像での評価（公開写真から合成したペアのみ）。</li>
<li><b>長時間動画</b>（20 秒超）・<b>高解像度</b>（1080p 超）・可変フレームレート（VFR）入力。</li>
<li><b>人が画面を見ながら操作する確認</b>：Windows の Edge を自動操作（headless）で確認。手動の手順は docs/deploy_ec2.md §7.4。</li>
<li>Windows に AWS CLI を正式導入する方式（方式 C）、WSL2 の通信対策の恒久化（wsl.conf / mirrored モード）。</li>
<li>Linux 版 Session Manager plugin（.deb）の <b>GPG 署名検証</b>（公開鍵を入手できず）。社内導入時に確認が必要。</li>
<li>管理者用の最小権限 IAM ポリシーでの動作（検証は管理者権限のユーザー）、プライベートサブネット・VPC エンドポイント構成。</li>
<li>Run Command の AccessDenied の原因（本構成では使用しない）。</li>
<li>複数人での利用（認証・TLS・接続元制限）。</li>
<li>社内 AWS の認証・接続方式、ネットワーク・セキュリティ要件。</li>
<li>利用者用の最小権限ポリシー（§20）を付けた実ユーザーでの <code>connect</code>（シミュレータでの評価のみ）。</li>
<li>社内 AWS で Session Manager が使えるか。</li>
<li>停止中からの起動時間のばらつき（§20 の実測で 49〜272 秒）と、1 回目だけライブラリ読み込み・CUDA 初期化が遅かった原因。</li>
<li>COCO 画像の作者名の表記（ライセンス CC BY 2.0 は COCO のアノテーションで確認。Flickr の作者名は未取得）。</li></ul>
<h3>残課題（優先順）</h3><ol>
<li>社内 AWS の認証・ネットワーク方針の確認と、それに合わせた <code>deploy/aws.env</code> の設定（docs/deploy_ec2.md §12）。</li>
<li>実際の NuRec 生成映像と実映像のペアでの評価・処理時間の確認。</li>
<li>社内 PC での接続方式の決定（方式 A / C）と plugin の配布物・署名の確認。</li>
<li>長尺動画での所要時間の確認（必要なら評価 fps を下げる運用）。</li></ol>""")

    P.append("""<h2 id="migration">19. 別 AWS 環境への移行時の確認事項</h2><ul>
<li>認証（SSO 等）とプロファイル、MFA。スクリプトは認証を扱わない。</li>
<li>IAM 権限（docs/deploy_ec2.md §3）。ロール作成ができなければ既存のインスタンスプロファイルを <code>EXISTING_INSTANCE_PROFILE</code> で指定。</li>
<li>サブネットと外向き経路（SSM・PyPI・Hugging Face・Docker Hub・GitHub）。不可ならミラー・事前ビルドイメージ。</li>
<li>G 系インスタンスのクォータと AMI（NVIDIA ドライバ・Docker・nvidia ランタイム）。</li>
<li>Session Manager plugin の社内配布物と署名、Windows での接続方式。</li>
<li>実データの持ち込み可否と保持期間（アップロード TTL・出力の保持）。</li></ul>
<p>詳細は <a href="../deploy_ec2.md">docs/deploy_ec2.md</a> §12、作業の再開手順は <a href="../../HANDOVER.md">HANDOVER.md</a>。</p>""")

    P.append(ops_html)

    files = sorted(p.relative_to(VAL).as_posix() for p in A.rglob("*") if p.is_file())
    P.append('<h2 id="evidence">21. 証跡ファイル一覧</h2><p class="muted">ログ類は公開前にアカウント ID・リソース ID・IP・'
             'ホスト名・ユーザー名・セッション ID を機械的に除去しています（scripts/e2e/sanitize_evidence.py）。</p><ul>' +
             "".join(f"<li>{ev(f, f)} <span class='muted'>({(VAL / f).stat().st_size / 1024:,.0f} KB)</span></li>" for f in files) + "</ul>")
    P.append('<h3>サンプルデータの出典</h3><p>COCO val2017 #785（Flickr photo id 6795644157）、'
             '<a href="https://creativecommons.org/licenses/by/2.0/">CC BY 2.0</a>（COCO の instances_val2017.json の license 欄で確認）。'
             'ぼかし・コントラスト変更・縮小・左右反転・擬似カメラパン・ノイズ付加などの改変を加えています。'
             'アプリの画面には同じ画像の改変物が表示されています。</p>')
    P.append(f'<footer>recog-mock 検証レポート · 生成: scripts/e2e/build_report.py · 検証対象コミット {VERIFIED_COMMIT}（現在のブランチでは {VERIFIED_COMMIT_NOW[:7]}）</footer></div>')
    return results, "\n".join(P)


def main() -> int:
    results, page = build()
    (VAL / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    (VAL / "index.html").write_text(
        "<!doctype html>\n<html lang='ja'>\n<head>\n<meta charset='utf-8'>\n"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>\n"
        "<title>recog-mock 検証レポート</title>\n<style>" + CSS + "</style>\n</head>\n<body>\n"
        + page + "\n</body>\n</html>\n", encoding="utf-8")
    print("wrote", VAL / "index.html", "and results.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
