"""Small inline-SVG charts for the MVP2.1 report (no JavaScript, theme-aware via CSS classes).

Series colours are the fixed categorical order of the dataviz reference palette (blue, orange, aqua,
yellow, magenta, green), with separate steps for the dark theme; at most 4 series per chart. Each
mark has a <title> tooltip, and every chart in the report sits next to a table of the same numbers."""

from __future__ import annotations

import html


def _esc(x) -> str:
    return html.escape(str(x))


def line_chart(series: list[tuple[str, list[tuple[float, float | None]]]], *, x_label: str, y_label: str,
               y_max: float = 1.0, y_min: float = 0.0, width: int = 520, height: int = 230,
               band: tuple[float, float] | None = None, x_ticks: list[float] | None = None) -> str:
    """series: [(name, [(x, y), ...])]; y None = no point. Classes s1..s6 colour the lines."""
    pad_l, pad_r, pad_t, pad_b = 48, 14, 14, 44
    xs = sorted({x for _, pts in series for x, _ in pts})
    if not xs:
        return ""
    x0, x1 = min(xs), max(xs)
    if x0 == x1:
        x1 = x0 + 1
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b
    total_h = height + 18 * len(series) + 4       # legend rows below the plot

    def X(x):
        return pad_l + (x - x0) / (x1 - x0) * pw

    def Y(y):
        return pad_t + (1 - (y - y_min) / (y_max - y_min)) * ph

    out = [f'<svg viewBox="0 0 {width} {total_h}" class="chart" role="img" aria-label="{_esc(y_label)} vs {_esc(x_label)}">']
    for i in range(5):
        yv = y_min + (y_max - y_min) * i / 4
        out.append(f'<line class="grid" x1="{pad_l}" x2="{pad_l + pw}" y1="{Y(yv):.1f}" y2="{Y(yv):.1f}"/>'
                   f'<text class="tick" x="{pad_l - 6}" y="{Y(yv) + 4:.1f}" text-anchor="end">{yv:g}</text>')
    if band:
        out.append(f'<rect class="band" x="{pad_l}" width="{pw}" y="{Y(band[1]):.1f}" height="{max(0, Y(band[0]) - Y(band[1])):.1f}"/>')
    for xv in (x_ticks or xs):
        out.append(f'<text class="tick" x="{X(xv):.1f}" y="{pad_t + ph + 16}" text-anchor="middle">{xv:g}</text>')
    out.append(f'<text class="lab" x="{pad_l + pw / 2:.1f}" y="{height - 8}" text-anchor="middle">{_esc(x_label)}</text>')
    out.append(f'<text class="lab" transform="translate(12,{pad_t + ph / 2:.1f}) rotate(-90)" text-anchor="middle">{_esc(y_label)}</text>')
    for k, (name, pts) in enumerate(series):
        cls = f"s{k % 6 + 1}"
        pts = [(x, y) for x, y in sorted(pts) if y is not None]
        if len(pts) > 1:
            d = " ".join(f"{'M' if i == 0 else 'L'}{X(x):.1f},{Y(y):.1f}" for i, (x, y) in enumerate(pts))
            out.append(f'<path class="line {cls}" d="{d}"/>')
        for x, y in pts:
            out.append(f'<circle class="pt {cls}" cx="{X(x):.1f}" cy="{Y(y):.1f}" r="4"><title>{_esc(name)}: {x:g} → {y:.3g}</title></circle>')
        ly = height + 14 + k * 18
        out.append(f'<rect class="sw {cls}" x="{pad_l}" y="{ly - 10}" width="12" height="12" rx="2"/>'
                   f'<text class="leg" x="{pad_l + 18}" y="{ly}">{_esc(name[:60])}</text>')
    out.append("</svg>")
    return "".join(out)


def bar_chart(groups: list[tuple[str, list[tuple[str, float | None]]]], *, y_label: str, y_max: float = 1.0,
              width: int = 520, height: int = 230) -> str:
    """groups: [(group label, [(series name, value)])] -> grouped bars."""
    pad_l, pad_r, pad_t, pad_b = 48, 14, 14, 30
    names = []
    for _, vals in groups:
        for n, _ in vals:
            if n not in names:
                names.append(n)
    if not groups:
        return ""
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b
    gw = pw / len(groups)
    bw = max(3.0, gw * 0.8 / max(1, len(names)))

    def Y(y):
        return pad_t + (1 - y / y_max) * ph

    out = [f'<svg viewBox="0 0 {width} {height + 24}" class="chart" role="img" aria-label="{_esc(y_label)}">']
    for i in range(5):
        yv = y_max * i / 4
        out.append(f'<line class="grid" x1="{pad_l}" x2="{pad_l + pw}" y1="{Y(yv):.1f}" y2="{Y(yv):.1f}"/>'
                   f'<text class="tick" x="{pad_l - 6}" y="{Y(yv) + 4:.1f}" text-anchor="end">{yv:g}</text>')
    for gi, (label, vals) in enumerate(groups):
        gx = pad_l + gi * gw + gw * 0.1
        for n, v in vals:
            k = names.index(n)
            if v is None:
                continue
            x, w = gx + k * bw, bw - 2          # 2px surface gap between adjacent bars
            top, base = Y(v), Y(0)
            r = min(4.0, w / 2, max(0.0, base - top))   # rounded data end, square on the baseline
            d = (f"M{x:.1f},{base:.1f}V{top + r:.1f}Q{x:.1f},{top:.1f} {x + r:.1f},{top:.1f}H{x + w - r:.1f}"
                 f"Q{x + w:.1f},{top:.1f} {x + w:.1f},{top + r:.1f}V{base:.1f}Z")
            out.append(f'<path class="bar s{k % 6 + 1}" d="{d}"><title>{_esc(label)} / {_esc(n)}: {v:.3g}</title></path>')
        out.append(f'<text class="tick" x="{pad_l + gi * gw + gw / 2:.1f}" y="{pad_t + ph + 16}" text-anchor="middle">{_esc(label[:16])}</text>')
    out.append(f'<text class="lab" transform="translate(12,{pad_t + ph / 2:.1f}) rotate(-90)" text-anchor="middle">{_esc(y_label)}</text>')
    lx = pad_l
    for k, n in enumerate(names):
        ly = height + 12
        out.append(f'<rect class="sw s{k % 6 + 1}" x="{lx}" y="{ly - 10}" width="12" height="12" rx="2"/>'
                   f'<text class="leg" x="{lx + 18}" y="{ly}">{_esc(n[:24])}</text>')
        lx += 18 + 8 * len(n[:24]) + 22
    out.append("</svg>")
    return "".join(out)


CHART_CSS = """
.chart{width:100%;height:auto;display:block;margin:.4em 0;
--c1:#257de0;--c2:#f47230;--c3:#00b894;--c4:#f2a600;--c5:#ee7fac;--c6:#008a17}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]) .chart{--c1:#338ced;--c2:#e76624;--c3:#00a888;--c4:#d28e05;
--c5:#e24d8b;--c6:#0aac23}}
:root[data-theme="dark"] .chart{--c1:#338ced;--c2:#e76624;--c3:#00a888;--c4:#d28e05;--c5:#e24d8b;--c6:#0aac23}
.chart .grid{stroke:var(--line);stroke-width:1}
.chart .tick{fill:var(--muted);font-size:12px}.chart .leg{fill:var(--fg);font-size:13px}.chart .lab{fill:var(--fg);font-size:13px}
.chart .line{fill:none;stroke-width:2}.chart .band{fill:var(--band)}.chart .pt{stroke:var(--bg);stroke-width:2}
.chart .s1{stroke:var(--c1);fill:var(--c1)}.chart .s2{stroke:var(--c2);fill:var(--c2)}.chart .s3{stroke:var(--c3);fill:var(--c3)}
.chart .s4{stroke:var(--c4);fill:var(--c4)}.chart .s5{stroke:var(--c5);fill:var(--c5)}.chart .s6{stroke:var(--c6);fill:var(--c6)}
.chart path.line{fill:none}.chart path.bar,.chart rect.sw{stroke:none}
"""
