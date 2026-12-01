"""CSV / manifest export and the Markdown summaries."""

import csv
import json

import pytest

from app.alignment import StreamTiming, build_alignment
from app.config import EvalConfig, InferenceConfig, build_manifest, sha256_file
from app.evaluator import FRAME_CSV_COLUMNS, evaluate_frame_pair, summarize
from app.metrics import Detection
from app.report import (
    alignment_markdown,
    manifest_markdown,
    slugify,
    summary_markdown,
    write_detections_csv,
    write_frames_csv,
    write_manifest,
    write_summary_csv,
)


def det(x1, y1, x2, y2, score=0.9):
    return Detection(box=(x1, y1, x2, y2), score=score)


FRAMES = [
    evaluate_frame_pair([det(0, 0, 10, 10, 0.9)], [det(1, 1, 11, 11, 0.8)], sample_index=0, timestamp_sec=0.0, frame_size=(640.0, 480.0)),
    evaluate_frame_pair([det(0, 0, 10, 10, 0.9)], [], sample_index=1, timestamp_sec=0.5),
    evaluate_frame_pair([], [], sample_index=2, timestamp_sec=1.0),
]


def test_frames_csv_header_matches_the_schema(tmp_path):
    path = write_frames_csv(FRAMES, tmp_path / "frames.csv")
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert tuple(rows[0].keys()) == FRAME_CSV_COLUMNS
    assert len(rows) == 3


def test_frames_csv_writes_empty_cells_rather_than_nan(tmp_path):
    path = write_frames_csv(FRAMES, tmp_path / "frames.csv")
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    excluded = rows[2]
    assert excluded["status"] == "neither"
    assert excluded["evaluable"] == "false"
    assert excluded["primary_iou"] == ""
    assert "nan" not in ",".join(excluded.values()).lower()


def test_frames_csv_keeps_the_exclusion_reason(tmp_path):
    path = write_frames_csv(FRAMES, tmp_path / "frames.csv")
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert "excluded" in rows[2]["exclusion_reason"]


def test_detections_csv_has_one_row_per_detection(tmp_path):
    rows = [
        (0, 0.0, 0, "real", [det(0, 0, 10, 10, 0.9), det(20, 20, 30, 30, 0.6)]),
        (0, 0.0, 0, "generated", [det(1, 1, 11, 11, 0.8)]),
        (1, 0.5, 15, "real", []),
    ]
    path = write_detections_csv(rows, tmp_path / "detections.csv")
    with open(path, newline="", encoding="utf-8") as fh:
        out = list(csv.DictReader(fh))
    assert len(out) == 3
    assert {r["stream"] for r in out} == {"real", "generated"}
    assert out[0]["center_x"] == "5" and out[0]["center_y"] == "5"
    assert out[0]["frame_index"] == "0"


def test_summary_csv_is_long_format(tmp_path):
    path = write_summary_csv(summarize(FRAMES), tmp_path / "summary.csv")
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == ["metric", "value"]
    table = dict(rows[1:])
    assert table["n_samples"] == "3"
    assert table["n_excluded_neither"] == "1"
    assert table["n_evaluable"] == "2"


def test_manifest_round_trips(tmp_path):
    manifest = build_manifest(
        InferenceConfig(), EvalConfig(score_threshold=0.42),
        inputs={"real": {"name": "a.mp4"}},
        resolved={"device": "cpu", "target_label_id": 0},
    )
    path = write_manifest(manifest, tmp_path / "manifest.json")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["inference_config"]["model_id"] == "PekingU/rtdetr_v2_r50vd"
    assert loaded["inference_config"]["raw_score_floor"] == 0.05
    assert loaded["eval_config"]["score_threshold"] == 0.42
    assert loaded["resolved"]["target_label_id"] == 0
    assert "created_utc" in loaded
    assert "runtime" in loaded


def test_sha256_file_is_content_addressed(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    a.write_bytes(b"same"); b.write_bytes(b"same"); c.write_bytes(b"different")
    assert sha256_file(a) == sha256_file(b)
    assert sha256_file(a) != sha256_file(c)


def test_summary_markdown_reports_the_exclusion_count():
    text = summary_markdown(summarize(FRAMES))
    assert "2** of **3** samples are evaluable" in text
    assert "no person in either stream" in text
    assert "Detection agreement" in text


def test_summary_markdown_flags_an_empty_evaluation():
    text = summary_markdown(summarize([evaluate_frame_pair([], [])]))
    assert "Nothing was evaluable" in text


def test_alignment_markdown_surfaces_warnings():
    plan = build_alignment(
        StreamTiming("real", 30.0, 300, 10.0, 1920, 1080),
        StreamTiming("generated", 25.0, 250, 10.0, 960, 540),
    )
    text = alignment_markdown(plan)
    assert "Time correspondence check" in text
    assert "Findings requiring attention" in text
    assert "frame rates differ" in text
    assert "1920×1080" in text


def test_alignment_markdown_confirms_a_clean_pair():
    plan = build_alignment(
        StreamTiming("real", 30.0, 300, 10.0, 1920, 1080),
        StreamTiming("generated", 30.0, 300, 10.0, 1920, 1080),
    )
    assert "No frame-rate, duration or resolution mismatch" in alignment_markdown(plan)


def test_manifest_markdown_lists_the_frozen_settings():
    manifest = build_manifest(
        InferenceConfig(), EvalConfig(),
        resolved={"device": "cuda", "device_name": "NVIDIA L4", "target_label_id": 0, "target_class": "person"},
    )
    text = manifest_markdown(manifest)
    assert "PekingU/rtdetr_v2_r50vd" in text
    assert "NVIDIA L4" in text
    assert "manifest.json" in text


@pytest.mark.parametrize(
    "raw,expected",
    [("hello world", "hello-world"), ("a/b\\c", "a-b-c"), ("", "run"), ("ok_name-1.mp4", "ok_name-1.mp4")],
)
def test_slugify(raw, expected):
    assert slugify(raw) == expected
