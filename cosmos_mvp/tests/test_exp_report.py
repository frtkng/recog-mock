"""MVP2.1 report, charts, case images and the RT-DETR grouping (no NIM, no GPU, no torch)."""

import json
import re
import shutil
from pathlib import Path

import yaml
from PIL import Image

from cosmos_mvp.exp import cases, charts, report, rtdetr, spec

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs" / "mvp2.1" / "evidence"


def test_line_chart_has_every_series_in_the_legend_and_a_tooltip_per_point():
    svg = charts.line_chart([("first series", [(0, 0.0), (1, 0.5)]), ("second", [(0, 1.0), (1, None)])],
                            x_label="x", y_label="y", band=(0, 0.2))
    assert svg.startswith("<svg") and svg.endswith("</svg>")
    assert "first series" in svg and "second" in svg
    assert svg.count("<circle") == 3                      # None is not drawn
    assert svg.count("<title>") == 3 and 'class="band"' in svg


def test_bar_chart_skips_missing_values_and_keeps_bars_on_the_baseline():
    svg = charts.bar_chart([("car", [("A", 0.5), ("B", None)]), ("person", [("A", 1.0), ("B", 0.25)])], y_label="P")
    assert svg.count('class="bar') == 3
    bases = {float(m) for m in re.findall(r'd="M[\d.]+,([\d.]+)V', svg)}
    assert len(bases) == 1                                # every bar starts at the same baseline


def test_case_render_draws_boxes_and_puts_the_inset_away_from_the_zoom_region():
    im = Image.new("RGB", (2000, 1000), (90, 90, 90))
    out = cases.render(im, [[100, 800, 160, 860]], zoom=[0.0, 0.7, 0.15, 0.95])
    assert out.size == (960, 480)
    px = out.load()
    magenta = sum(1 for x in range(out.width) for y in range(out.height) if px[x, y] == cases.BOX)
    assert magenta > 50
    # the zoom region is bottom-left, so the inset (white frame) goes to the top-right corner
    assert any(px[x, 10] == cases.FRAME for x in range(out.width - 40, out.width))
    assert not any(px[x, 10] == cases.FRAME for x in range(0, 40))
    assert cases._corner((960, 480), (300, 200), (0, 300, 150, 480), 8) == (652, 8)
    assert cases._corner((960, 480), (300, 200), (0, 300, 150, 480), 8, prefer="tl") == (8, 8)


def test_qname_and_cells():
    assert report.qname("speed_limit_value.b4") == "speed_limit_value"
    assert report.qname("tl_color.b4t") == "tl_color"
    assert report.qname("g.car.g1") == "car (g1)"
    assert report.qname("mvp2.lane.colors") == "mvp2.lane.colors"
    g = {"kind": "grounding", "n": 3, "truncated": 3, "counts": [None, None, None]}
    assert report.grounding_text(g) == "打ち切り"
    v = {"kind": "vqa", "n": 3, "norm_mode": "yes", "norm_mode_share": 2 / 3}
    assert report.vqa_text(v) == "yes (2/3)"
    assert 'class="chg"' in report.cell(v, {"kind": "vqa", "norm_mode": "no"})


def test_report_builds_from_the_committed_evidence(tmp_path):
    """Every table comes from summary_*.json: the generated page carries the measured numbers."""
    out = report.build(EVIDENCE, tmp_path / "report")
    html = out.read_text(encoding="utf-8")
    for anchor in ("summary", "verdicts", "exp-a1", "exp-a3", "exp-a4", "exp-a5", "exp-b1", "exp-b2", "exp-c1", "exp-c3",
                   "exp-d2", "exp-e1", "exp-e2", "exp-v", "failures", "todo"):
        assert f'id="{anchor}"' in html, anchor
    assert "temperature 0.7 では 12/21 組" in html and "temperature 0.0 では 0/21 組" in html
    assert '<p class="muted">未実施。</p>' not in html
    cs = json.loads((EVIDENCE / "cases" / "cases.json").read_text(encoding="utf-8"))
    for c in cs:
        assert (tmp_path / "report" / "cases" / f"{c['name']}.jpg").exists()
    assert "<script" not in html                          # static page, no JavaScript


def test_report_shows_missing_experiments_as_not_run(tmp_path):
    ev = tmp_path / "ev"
    ev.mkdir()
    shutil.copy(EVIDENCE / "summary_A1_temperature.json", ev)
    html = report.build(ev, tmp_path / "out").read_text(encoding="utf-8")
    assert '<p class="muted">未実施。</p>' in html and 'id="exp-a1"' in html


def test_committed_cases_are_listed_with_their_inputs():
    spec_cases = yaml.safe_load((spec.CONFIG_DIR / "cases.yaml").read_text(encoding="utf-8"))["cases"]
    meta = {c["name"]: c for c in json.loads((EVIDENCE / "cases" / "cases.json").read_text(encoding="utf-8"))}
    assert [c["name"] for c in spec_cases] == list(meta)
    for c in spec_cases:
        assert meta[c["name"]]["input_sha256"] and meta[c["name"]]["title"] == c["title"]
    assert (EVIDENCE / "cases" / "ATTRIBUTION.md").exists()
    assert not any("shibuya" in c["image"] for c in spec_cases)     # billboard faces (dataset.md)


def test_rtdetr_groups_match_the_cosmos_targets_and_ground_truth_keys():
    assert rtdetr.GROUPS["vehicle"] >= rtdetr.GROUPS["car"]
    assert rtdetr.GROUPS["two_wheeler"] == {"bicycle", "motorcycle"}
    gt = spec.load_gt()
    coco = [k for k in gt if k.startswith("coco_")]
    assert coco
    keys = {k.split(".", 1)[1] for img in coco for k in gt[img] if k.startswith("boxes.")}
    assert set(rtdetr.GROUPS) <= keys
