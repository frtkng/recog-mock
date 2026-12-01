"""Plotly time-series figures for the comparison report.

Colour semantics, held constant everywhere in the app:

    blue   -> the real camera stream
    orange -> the NuRec-generated stream
    aqua   -> a derived agreement measure (IoU, centre distance)

Those are slots 1-3 of the reference categorical palette, which are the three
that clear the all-pairs CVD and normal-vision gates in both light and dark
mode. Frame *status* uses the reserved status palette instead, and is encoded by
y-axis position + written label as well as by colour, so hue never carries the
meaning on its own.

Each measure gets its own panel: no chart in here has two y-scales.
"""

from __future__ import annotations

from typing import Sequence

import plotly.graph_objects as go
from plotly.subplots import make_subplots

from .evaluator import DetectionStatus, FrameEvaluation

FONT_FAMILY = 'system-ui, -apple-system, "Segoe UI", sans-serif'


class Theme:
    """Chart chrome + series inks for one mode."""

    def __init__(self, mode: str) -> None:
        self.mode = mode
        dark = mode == "dark"
        self.surface = "#191919" if dark else "#ffffff"
        self.plane = "#0b0b0b" if dark else "#f9f9f9"
        self.ink = "#efefef" if dark else "#191919"
        self.ink2 = "#9c9c9c" if dark else "#666666"
        self.grid = "#303030" if dark else "#e7e7e7"
        self.axis = "#474747" if dark else "#c2c2c2"
        # Series
        self.real = "#338ced" if dark else "#257de0"
        self.gen = "#e76624" if dark else "#f47230"
        self.agree = "#00a888" if dark else "#00b894"
        # Status (fixed, never themed)
        self.good = "#0aac23"
        self.warning = "#fbb315"
        self.serious = "#f18a59"
        self.critical = "#dc3c3d"
        self.muted = "#9c9c9c" if dark else "#c2c2c2"


def get_theme(mode: str = "light") -> Theme:
    return Theme("dark" if str(mode).lower() == "dark" else "light")


LABEL_REAL = "Real camera"
LABEL_GEN = "NuRec generated"

#: Written labels + reserved status colours for the frame-status timeline.
STATUS_DISPLAY: dict[DetectionStatus, tuple[str, str]] = {
    DetectionStatus.BOTH: ("both detected", "good"),
    DetectionStatus.REAL_ONLY: ("detected in real only", "critical"),
    DetectionStatus.GEN_ONLY: ("detected in generated only", "serious"),
    DetectionStatus.NEITHER: ("neither — excluded", "muted"),
    DetectionStatus.OUT_OF_RANGE: ("no counterpart — excluded", "muted"),
}

STATUS_ORDER: tuple[DetectionStatus, ...] = (
    DetectionStatus.BOTH,
    DetectionStatus.REAL_ONLY,
    DetectionStatus.GEN_ONLY,
    DetectionStatus.NEITHER,
    DetectionStatus.OUT_OF_RANGE,
)


def _base_layout(
    fig: go.Figure,
    theme: Theme,
    *,
    height: int,
    title: str,
    subtitle: str = "",
    margin: dict[str, int] | None = None,
    legend_y: float = -0.20,
) -> None:
    """Shared chrome.

    The legend sits *below* the plot: anything placed above it would collide
    with the two-line title, and subplot rows leave no free band up there.
    """
    heading = title if not subtitle else f"{title}<br><span style='font-size:12px;color:{theme.ink2}'>{subtitle}</span>"
    fig.update_layout(
        title={
            "text": heading, "x": 0, "xanchor": "left",
            "y": 0.97, "yanchor": "top",
            "font": {"size": 15, "color": theme.ink},
        },
        height=height,
        paper_bgcolor=theme.surface,
        plot_bgcolor=theme.surface,
        font={"family": FONT_FAMILY, "size": 12, "color": theme.ink2},
        margin=margin or {"l": 72, "r": 150, "t": 88, "b": 110},
        hovermode="x unified",
        hoverlabel={"font": {"family": FONT_FAMILY, "size": 12}},
        legend={
            "orientation": "h",
            "yanchor": "top",
            "y": legend_y,
            "x": 0,
            "font": {"color": theme.ink2},
            "bgcolor": "rgba(0,0,0,0)",
        },
        showlegend=False,
    )
    fig.update_xaxes(
        gridcolor=theme.grid, zeroline=False, linecolor=theme.axis,
        tickfont={"color": theme.ink2}, title_font={"color": theme.ink2},
        showspikes=True, spikethickness=1, spikedash="dot", spikecolor=theme.axis, spikemode="across",
    )
    fig.update_yaxes(
        gridcolor=theme.grid, zeroline=False, linecolor=theme.axis,
        tickfont={"color": theme.ink2}, title_font={"color": theme.ink2},
    )


def empty_figure(message: str, mode: str = "light") -> go.Figure:
    theme = get_theme(mode)
    fig = go.Figure()
    fig.add_annotation(
        text=message, showarrow=False, xref="paper", yref="paper", x=0.5, y=0.5,
        font={"family": FONT_FAMILY, "size": 13, "color": theme.ink2},
    )
    fig.update_layout(
        height=240, paper_bgcolor=theme.surface, plot_bgcolor=theme.surface,
        xaxis={"visible": False}, yaxis={"visible": False}, margin={"l": 20, "r": 20, "t": 20, "b": 20},
    )
    return fig


def _direct_labels(
    fig: go.Figure,
    entries: list[tuple[float, float, str, str]],
    *,
    row: int,
    col: int = 1,
    min_separation: float = 0.06,
) -> None:
    """Name each series at its last point, nudging labels apart when they collide.

    ``entries`` are ``(x, y, text, colour)``. Two series that end at nearly the
    same value would otherwise print on top of each other and be unreadable, so
    they are pushed apart by a few pixels while staying beside their own line.
    """
    entries = sorted(entries, key=lambda e: e[1])
    shifts = [0] * len(entries)
    if len(entries) == 2 and abs(entries[1][1] - entries[0][1]) < min_separation:
        shifts = [-9, 9]
    for (x, y, text, color), shift in zip(entries, shifts):
        fig.add_annotation(
            x=x, y=y, text=f" {text}", showarrow=False, xanchor="left", yanchor="middle",
            yshift=shift,
            font={"family": FONT_FAMILY, "size": 11, "color": color},
            row=row, col=col,
        )


def build_timeseries_figure(
    frames: Sequence[FrameEvaluation],
    *,
    score_threshold: float,
    iou_threshold: float,
    normalized_distance: bool = False,
    single_target_mode: bool = False,
    mode: str = "light",
) -> go.Figure:
    """Three stacked panels over a shared time axis.

    ``single_target_mode`` plots the Single Target figures (1:1 frames, no IoU
    gate, IoU 0 included) instead of the IoU-matched primary pair.

    Panel 1 IoU, panel 2 centre distance, panel 3 the two confidences. Gaps are
    real gaps: a frame with no matched pair breaks the line rather than being
    interpolated over, so a stretch of disagreement cannot hide inside a trend.
    """
    theme = get_theme(mode)
    if not frames:
        return empty_figure("No frames evaluated yet.", mode)

    t = [f.timestamp_sec for f in frames]
    source = [(f.single_target if single_target_mode else f.primary) for f in frames]
    iou = [m.iou if m is not None else None for m in source]
    if normalized_distance:
        dist = [m.center_distance_norm if m is not None else None for m in source]
        dist_title = "Centre distance (frame diagonals)"
    else:
        dist = [m.center_distance if m is not None else None for m in source]
        dist_title = "Centre distance (px)"
    conf_real = [f.top_conf_real for f in frames]
    conf_gen = [f.top_conf_gen for f in frames]

    single_point = len(frames) == 1
    line_mode = "markers" if single_point else "lines"

    # No subplot_titles: Plotly anchors those just above each row's domain,
    # where row 1's would sit underneath the figure title. The measure name
    # belongs on the y-axis anyway.
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.08)

    fig.add_trace(
        go.Scatter(
            x=t, y=iou, name="IoU", mode=line_mode, connectgaps=False,
            showlegend=False,  # single series; the y-axis title names it
            line={"color": theme.agree, "width": 2}, marker={"color": theme.agree, "size": 9},
            hovertemplate="IoU %{y:.3f}<extra></extra>",
        ),
        row=1, col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=t, y=dist, name="Centre distance", mode=line_mode, connectgaps=False,
            showlegend=False,  # single series; the y-axis title names it
            line={"color": theme.agree, "width": 2}, marker={"color": theme.agree, "size": 9},
            hovertemplate=("distance %{y:.4f}<extra></extra>" if normalized_distance else "distance %{y:.1f} px<extra></extra>"),
        ),
        row=2, col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=t, y=conf_real, name=LABEL_REAL, mode=line_mode, connectgaps=False,
            line={"color": theme.real, "width": 2}, marker={"color": theme.real, "size": 9},
            hovertemplate=LABEL_REAL + " %{y:.3f}<extra></extra>",
        ),
        row=3, col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=t, y=conf_gen, name=LABEL_GEN, mode=line_mode, connectgaps=False,
            line={"color": theme.gen, "width": 2}, marker={"color": theme.gen, "size": 9},
            hovertemplate=LABEL_GEN + " %{y:.3f}<extra></extra>",
        ),
        row=3, col=1,
    )

    # Reference hairlines for the operating thresholds. The IoU match gate
    # does not apply in Single Target Mode, so it is not drawn there.
    if not single_target_mode:
        fig.add_hline(
            y=iou_threshold, row=1, col=1, line={"color": theme.axis, "width": 1, "dash": "dot"},
            annotation_text=f"match threshold {iou_threshold:.2f}",
            annotation_position="top right",
            annotation_font={"size": 10, "color": theme.ink2},
        )
    fig.add_hline(
        y=score_threshold, row=3, col=1, line={"color": theme.axis, "width": 1, "dash": "dot"},
        annotation_text=f"confidence threshold {score_threshold:.2f}",
        annotation_position="top right",
        annotation_font={"size": 10, "color": theme.ink2},
    )

    _base_layout(
        fig, theme, height=640,
        title=(
            "Recognition agreement over time — Single Target Mode"
            if single_target_mode else "Recognition agreement over time — IoU matching"
        ),
        subtitle=(
            "Breaks are frames without exactly one detection per stream (or no geometry) — not interpolated."
            if single_target_mode
            else "Breaks in a line are frames with no matched person — not interpolated."
        ),
        margin={"l": 78, "r": 152, "t": 92, "b": 112},
        legend_y=-0.22,
    )
    fig.update_layout(showlegend=True)

    fig.update_yaxes(title_text="IoU", range=[0, 1.03], row=1, col=1)
    fig.update_yaxes(title_text=dist_title, rangemode="tozero", row=2, col=1)
    fig.update_yaxes(title_text="Confidence", range=[0, 1.03], row=3, col=1)
    fig.update_xaxes(title_text="Time (s, real-stream timeline)", row=3, col=1)

    def last_defined(values):
        return next(((x, y) for x, y in zip(reversed(t), reversed(values)) if y is not None), None)

    confidence_labels = []
    for values, color, label in ((conf_real, theme.real, LABEL_REAL), (conf_gen, theme.gen, LABEL_GEN)):
        point = last_defined(values)
        if point is not None:
            confidence_labels.append((point[0], point[1], label, color))
    if confidence_labels:
        _direct_labels(fig, confidence_labels, row=3)

    return fig


def build_status_figure(frames: Sequence[FrameEvaluation], *, mode: str = "light") -> go.Figure:
    """When the two streams agreed, and how they disagreed, over time.

    One row per outcome: position and the written row label carry the meaning;
    the reserved status colour only reinforces it.
    """
    theme = get_theme(mode)
    if not frames:
        return empty_figure("No frames evaluated yet.", mode)

    buckets: dict[DetectionStatus, list[float]] = {s: [] for s in STATUS_ORDER}
    for f in frames:
        buckets.setdefault(f.status, []).append(f.timestamp_sec)

    present = [s for s in STATUS_ORDER if buckets.get(s)]
    if not present:
        return empty_figure("No frames evaluated yet.", mode)

    fig = go.Figure()
    categories: list[str] = []
    for status in present:
        label, color_role = STATUS_DISPLAY[status]
        count = len(buckets[status])
        row_label = f"{label}  ({count})"
        categories.append(row_label)
        xs = buckets[status]
        fig.add_trace(
            go.Scatter(
                x=xs,
                y=[row_label] * len(xs),
                mode="markers",
                name=label,
                marker={"color": getattr(theme, color_role), "size": 9, "symbol": "square"},
                hovertemplate="t=%{x:.3f}s<br>" + label + "<extra></extra>",
                showlegend=False,
            )
        )

    _base_layout(
        fig, theme, height=max(230, 128 + 42 * len(present)),
        title="Frame-by-frame detection status",
        subtitle="Rows marked “excluded” carry no agreement information and are held out of every rate and average.",
        margin={"l": 260, "r": 40, "t": 86, "b": 56},
    )
    fig.update_layout(hovermode="closest")
    fig.update_yaxes(
        categoryorder="array",
        categoryarray=list(reversed(categories)),
        type="category",
        tickfont={"color": theme.ink, "size": 11},
    )
    fig.update_xaxes(title_text="Time (s, real-stream timeline)")
    return fig
