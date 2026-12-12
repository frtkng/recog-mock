"""Small inline-SVG charts for the MVP2.1 report (no JavaScript, theme-aware via CSS classes)."""

from __future__ import annotations

import html


def _esc(x) -> str:
    return html.escape(str(x))


def line_chart(series: list[tuple[str, list[tuple[float, float | None]]]], *, x_label: str, y_label: str,
               y_max: float = 1.0, y_min: float = 0.0, width: int = 640, height: int = 260,
               band: tuple[float, float] | None = None, x_ticks: list[float] | None = None) -> str:
    """series: [(name, [(x, y), ...])]; y None = no point. Classes s1..s6 colour the lines."""
    pad_l, pad_r, pad_t, pad_b = 48, 140, 14, 40
    xs = sorted({x for _, pts in series for x, _ in pts})
    if not xs:
        return ""
    x0, x1 = min(xs), max(xs)
    if x0 == x1:
        x1 = x0 + 1
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b

    def X(x):
        return pad_l + (x - x0) / (x1 - x0) * pw

    def Y(y):
        return pad_t + (1 - (y - y_min) / (y_max - y_min)) * ph

    out = [f'<svg viewBox="0 0 {width} {height}" class="chart" role="img" aria-label="{_esc(y_label)} vs {_esc(x_label)}">']
    for i in range(5):
        yv = y_min + (y_max - y_min) * i / 4
        out.append(f'<line class="grid" x1="{pad_l}" x2="{pad_l + pw}" y1="{Y(yv):.1f}" y2="{Y(yv):.1f}"/>'
                   f'<text class="tick" x="{pad_l - 6}" y="{Y(yv) + 4:.1f}" text-anchor="end">{yv:g}</text>')
    if band:
        out.append(f'<rect class="band" x="{pad_l}" width="{pw}" y="{Y(band[1]):.1f}" height="{max(0, Y(band[0]) - Y(band[1])):.1f}"/>')
    for xv in (x_ticks or xs):
        out.append(f'<text class="tick" x="{X(xv):.1f}" y="{pad_t + ph + 16}" text-anchor="middle">{xv:g}</text>')
    out.append(f'<text class="lab" x="{pad_l + pw / 2:.1f}" y="{height - 6}" text-anchor="middle">{_esc(x_label)}</text>')
    out.append(f'<text class="lab" transform="translate(12,{pad_t + ph / 2:.1f}) rotate(-90)" text-anchor="middle">{_esc(y_label)}</text>')
    for k, (name, pts) in enumerate(series):
        cls = f"s{k % 6 + 1}"
        pts = [(x, y) for x, y in sorted(pts) if y is not None]
        if len(pts) > 1:
            d = " ".join(f"{'M' if i == 0 else 'L'}{X(x):.1f},{Y(y):.1f}" for i, (x, y) in enumerate(pts))
            out.append(f'<path class="line {cls}" d="{d}"/>')
        for x, y in pts:
            out.append(f'<circle class="pt {cls}" cx="{X(x):.1f}" cy="{Y(y):.1f}" r="3.2"><title>{_esc(name)}: {x:g} → {y:.3g}</title></circle>')
        ly = pad_t + 14 + k * 17
        out.append(f'<rect class="sw {cls}" x="{pad_l + pw + 12}" y="{ly - 9}" width="10" height="10" rx="2"/>'
                   f'<text class="leg" x="{pad_l + pw + 27}" y="{ly}">{_esc(name[:22])}</text>')
    out.append("</svg>")
    return "".join(out)


def bar_chart(groups: list[tuple[str, list[tuple[str, float | None]]]], *, y_label: str, y_max: float = 1.0,
              width: int = 640, height: int = 260) -> str:
    """groups: [(group label, [(series name, value)])] -> grouped bars."""
    pad_l, pad_r, pad_t, pad_b = 48, 140, 14, 56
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

    out = [f'<svg viewBox="0 0 {width} {height}" class="chart" role="img" aria-label="{_esc(y_label)}">']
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
            x = gx + k * bw
            out.append(f'<rect class="bar s{k % 6 + 1}" x="{x:.1f}" y="{Y(v):.1f}" width="{bw - 1:.1f}" height="{max(0.5, Y(0) - Y(v)):.1f}">'
                       f'<title>{_esc(label)} / {_esc(n)}: {v:.3g}</title></rect>')
        out.append(f'<text class="tick" x="{pad_l + gi * gw + gw / 2:.1f}" y="{pad_t + ph + 16}" text-anchor="middle">{_esc(label[:16])}</text>')
    out.append(f'<text class="lab" transform="translate(12,{pad_t + ph / 2:.1f}) rotate(-90)" text-anchor="middle">{_esc(y_label)}</text>')
    for k, n in enumerate(names):
        ly = pad_t + 14 + k * 17
        out.append(f'<rect class="sw s{k % 6 + 1}" x="{pad_l + pw + 12}" y="{ly - 9}" width="10" height="10" rx="2"/>'
                   f'<text class="leg" x="{pad_l + pw + 27}" y="{ly}">{_esc(n[:22])}</text>')
    out.append("</svg>")
    return "".join(out)


CHART_CSS = """
.chart{width:100%;height:auto;display:block;margin:.4em 0}.chart .grid{stroke:var(--line);stroke-width:1}
.chart .tick,.chart .leg{fill:var(--muted);font-size:11px}.chart .lab{fill:var(--fg);font-size:12px}
.chart .line{fill:none;stroke-width:2}.chart .band{fill:var(--band)}
.chart .s1{stroke:#257de0;fill:#257de0}.chart .s2{stroke:#f47230;fill:#f47230}.chart .s3{stroke:#00a888;fill:#00a888}
.chart .s4{stroke:#d28e05;fill:#d28e05}.chart .s5{stroke:#9b59b6;fill:#9b59b6}.chart .s6{stroke:#7f8c8d;fill:#7f8c8d}
.chart path.line{fill:none}
"""
