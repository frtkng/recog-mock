"""Gradio UI for MVP2. Builds components and formats results; computes nothing itself
(evaluation: cosmos_mvp.evaluate, storage: cosmos_mvp.store)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import gradio as gr

from .client import BackendInfo, NimClient
from .config import GROUNDING_MODES, InferenceParams, Settings
from .evaluate import ASSUMPTIONS, EvalRequest, evaluate
from .grounding import DEFAULT_TEMPLATE, STATUSES
from .images import ImageError, load_image
from .store import list_runs, load_run, save_run, zip_path
from .vqa import PresetCatalog, load_presets

log = logging.getLogger(__name__)

DEFAULT_TARGETS = "person, vehicle, two-wheeler (bicycle or motorcycle), traffic sign, traffic light"
BOX_HEADERS = ["role", "repeat", "target", "status", "#", "valid", "x1", "y1", "x2", "y2", "norm [0-1000]", "issue", "sec"]
CMP_HEADERS = ["repeat", "target", "real", "generated", "outcome", "geometry", "IoU", "dx px", "dy px", "dist px", "area gen/real"]
VQA1_HEADERS = ["repeat", "id", "question", "status", "answer", "sec"]
VQA2_HEADERS = ["repeat", "id", "question", "real answer", "generated answer", "real status", "gen status", "sec (r/g)"]

HEADER = """## Cosmos 3 Nano Reasoner — Sim2Real semantic evaluator (MVP2, technical exploration)
Grounding (2D boxes) and VQA on still images. Real and generated images are evaluated
**independently** with the same model, prompts and parameters. No Ground Truth, no scoring:
VQA answers are for people to compare."""


def backend_markdown(info: BackendInfo) -> str:
    if not info.reachable:
        return f"### ⚠️ NIM unreachable at `{info.url}` — {info.error}"
    if info.fake:
        return (f"### 🟥 FAKE NIM — test responses, **no model is running** (`{info.model}`)\n"
                "Results are marked fake in the page, the images and the manifest. "
                "Never report them as Cosmos results.")
    ready = "ready" if info.ready else "**not ready yet** (the model may still be loading)"
    return f"### 🟩 Cosmos3 Reasoner NIM: `{info.model}` — {ready} · `{info.url}`"


def _rows(rows: list[list], width: int) -> list[list]:
    return rows or [[""] * width]


def _fmt(v: Any) -> Any:
    return "" if v is None else v


def box_rows(run: dict) -> list[list]:
    rows = []
    for role, res in run["results"].items():
        for g in res["grounding"]:
            if not g["boxes"]:
                rows.append([role, g["repeat"] + 1, g["target"], g["status"], "", "", "", "", "", "", "",
                             g.get("detail", ""), g["elapsed_s"]])
            for i, b in enumerate(g["boxes"]):
                px = b["bbox_px"] or [""] * 4
                rows.append([role, g["repeat"] + 1, g["target"], g["status"], i + 1, b["valid"], *px,
                             str(b["bbox_norm"]), b["issue"] or "", g["elapsed_s"]])
    return _rows(rows, len(BOX_HEADERS))


def comparison_rows(run: dict) -> list[list]:
    rows = []
    for rep in (run.get("comparison") or {}).get("per_repeat", []):
        for t in rep["targets"]:
            rows.append([rep["repeat"] + 1, t["target"], f"{t['real_status']} ({_fmt(t['real_count'])})",
                         f"{t['gen_status']} ({_fmt(t['gen_count'])})",
                         t["outcome"] + (f" — {t['excluded_reason']}" if t["excluded_reason"] else ""),
                         t["geometry"], _fmt(t["iou"]), _fmt(t["center_dx_px"]), _fmt(t["center_dy_px"]),
                         _fmt(t["center_distance_px"]), _fmt(t["area_ratio"])])
    return _rows(rows, len(CMP_HEADERS))


def vqa_rows(run: dict) -> list[list]:
    res = run["results"]
    if run["mode"] == "single":
        return _rows([[v["repeat"] + 1, v["question_id"] or "(free)", v["question"], v["status"],
                       v["answer"] or v.get("detail", ""), v["elapsed_s"]] for v in res["single"]["vqa"]],
                     len(VQA1_HEADERS))
    rows = []
    for r, g in zip(res["real"]["vqa"], res["generated"]["vqa"]):
        rows.append([r["repeat"] + 1, r["question_id"] or "(free)", r["question"], r["answer"] or r.get("detail", ""),
                     g["answer"] or g.get("detail", ""), r["status"], g["status"], f"{r['elapsed_s']} / {g['elapsed_s']}"])
    return _rows(rows, len(VQA2_HEADERS))


def status_markdown(run: dict) -> str:
    src = ("**Loaded from a saved run — no inference was run now.**" if run.get("source") == "saved"
           else "**New inference run.**")
    fake = "\n\n🟥 **FAKE NIM output — not a model result.**" if run.get("fake") else ""
    imgs = " · ".join(f"{role}: `{i['name']}` {i['width']}×{i['height']} sha256 `{i['sha256'][:12]}…`"
                      for role, i in run["images"].items())
    lines = [f"{src}{fake}", f"Run `{run['run_id']}` · {run['created_at']} · backend: {run.get('backend_label', '')} · "
             f"total {run.get('elapsed_s', '?')} s · app `{run['app']['git_commit'][:12]}`", imgs]
    if run["mode"] == "pair":
        c = run["comparison"]
        if not c["same_resolution"]:
            lines.append(f"⚠️ Resolutions differ ({c['real_size']} vs {c['gen_size']}): IoU and centre offsets "
                         "are **not computed** (no rescaling).")
        if c["per_repeat"] and run["request"]["targets"]:
            s = c["per_repeat"][0]["summary"]
            lines.append("Grounding outcomes (run 1): " + ", ".join(f"{k} {v}" for k, v in s.items())
                         + " — `excluded` = error / unable / unparseable on either side (counted, not evaluated).")
    counts: dict = {}
    for res in run["results"].values():
        for item in res["grounding"] + res["vqa"]:
            counts[item["status"]] = counts.get(item["status"], 0) + 1
    lines.append("Statuses: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return "\n\n".join(lines)


def _image(run_dir: Path, run: dict, role: str) -> str | None:
    arts = run.get("artifacts") or {}
    rel = arts.get(f"{role}_preview") or arts.get(f"{role}_annotated")
    return str(run_dir / rel) if rel else None


def _raw(run: dict) -> dict:
    return {"request": run["request"], "backend": run["backend"], "results": run["results"],
            "comparison": run.get("comparison")}


def build_ui(settings: Settings, client: NimClient | None = None, catalog: PresetCatalog | None = None) -> gr.Blocks:
    client = client or NimClient(settings.nim_url, settings.request_timeout_s)
    catalog = catalog or load_presets(settings.presets_dir)
    cat_choices = [(c.title, c.id) for c in catalog.categories]

    def _request(targets, questions, mode, template, max_tokens, temperature, top_p, top_k, seed, thinking, repeat):
        params = InferenceParams(max_tokens=int(max_tokens), temperature=float(temperature), top_p=float(top_p),
                                 top_k=int(top_k), seed=None if seed in (None, "") else int(seed),
                                 enable_thinking=bool(thinking))
        qs = [catalog.resolve(line) for line in (questions or "").splitlines() if line.strip()]
        return EvalRequest([t.strip() for t in (targets or "").split(",") if t.strip()], qs, params, mode,
                           template or DEFAULT_TEMPLATE, int(repeat))

    def _meta(scene, camera, ts) -> dict:
        return {k: v.strip() for k, v in (("scene_id", scene), ("camera_id", camera), ("timestamp", ts)) if v and v.strip()}

    def _run(images: dict, metas: dict, req: EvalRequest, progress) -> tuple[dict, Path]:
        backend = client.describe()
        if not backend.reachable:
            raise gr.Error(f"NIM unreachable at {settings.nim_url}: {backend.error}")
        run = evaluate(client, images, req, backend, settings, metas,
                       lambda d, t, label: progress((d, t), desc=label))
        return run, save_run(run, images, settings.output_dir)

    def run_single(file, scene, camera, ts, *opts, progress=gr.Progress()):
        if not file:
            raise gr.Error("Upload a PNG or JPEG image.")
        try:
            img = load_image(file)
            req = _request(*opts)
            req.validate()
        except (ImageError, ValueError) as exc:
            raise gr.Error(str(exc)) from exc
        run, d = _run({"single": img}, {"single": _meta(scene, camera, ts)}, req, progress)
        return (status_markdown(run), _image(d, run, "single"), box_rows(run), vqa_rows(run), _raw(run),
                str(zip_path(d)))

    def run_pair(real, gen, rs, rc, rt, gs, gc, gt, *opts, progress=gr.Progress()):
        if not real or not gen:
            raise gr.Error("Upload both the real and the generated image.")
        try:
            images = {"real": load_image(real), "generated": load_image(gen)}
            req = _request(*opts)
            req.validate()
        except (ImageError, ValueError) as exc:
            raise gr.Error(str(exc)) from exc
        run, d = _run(images, {"real": _meta(rs, rc, rt), "generated": _meta(gs, gc, gt)}, req, progress)
        return (status_markdown(run), _image(d, run, "real"), _image(d, run, "generated"), comparison_rows(run),
                box_rows(run), vqa_rows(run), _raw(run), str(zip_path(d)))

    def show_saved(run_id):
        if not run_id:
            raise gr.Error("Choose a saved run.")
        run, d = load_run(settings.output_dir, run_id)
        second = _image(d, run, "generated") if run["mode"] == "pair" else None
        first = _image(d, run, "real" if run["mode"] == "pair" else "single")
        return (status_markdown(run), first, second, comparison_rows(run), box_rows(run), vqa_rows(run),
                _raw(run), str(zip_path(d)))

    def refresh_runs():
        runs = list_runs(settings.output_dir)
        return gr.update(choices=[(f"{r['run_id']} · {r['mode']} · {'FAKE · ' if r['fake'] else ''}{r['images']}",
                                   r["run_id"]) for r in runs], value=None)

    def refresh_backend():
        return backend_markdown(client.describe())

    def category_questions(cid):
        qs = catalog.category(cid).questions if cid else []
        return gr.update(choices=[(f"{q.id}: {q.text}", q.id) for q in qs], value=[])

    def add_questions(current, cid, selected, whole):
        qs = catalog.category(cid).questions if cid else []
        picked = [q.text for q in qs if whole or q.id in (selected or [])]
        lines = [line for line in (current or "").splitlines() if line.strip()]
        return "\n".join(lines + [t for t in picked if t not in lines])

    with gr.Blocks(title="Cosmos 3 Nano Reasoner evaluator (MVP2)", analytics_enabled=False) as demo:
        gr.Markdown(HEADER)
        backend_md = gr.Markdown(elem_id="backend-banner", value=backend_markdown(client.describe()))
        with gr.Row():
            gr.Button("Refresh NIM status", elem_id="refresh-backend", size="sm").click(refresh_backend, None, backend_md)
        if settings.scheduled_stop:
            gr.Markdown(elem_id="scheduled-stop",
                        value=f"⏻ This instance powers itself off at **{settings.scheduled_stop}**. Save your results before then.")

        with gr.Accordion("Grounding targets, questions and inference settings (used by both tabs)", open=True):
            targets = gr.Textbox(label="Grounding targets (comma-separated; one request per target)",
                                 value=DEFAULT_TARGETS, elem_id="targets")
            with gr.Row():
                category = gr.Dropdown(cat_choices, label="Preset category", elem_id="preset-category", value=None)
                preset_q = gr.CheckboxGroup([], label="Preset questions", elem_id="preset-questions")
            with gr.Row():
                add_sel = gr.Button("Add selected questions", elem_id="add-selected", size="sm")
                add_all = gr.Button("Add whole category", elem_id="add-category", size="sm")
                clear_q = gr.Button("Clear questions", elem_id="clear-questions", size="sm")
            questions = gr.Textbox(label="Questions (one per line; edit freely — an edited preset becomes a free-form "
                                         "question, which still gets the common 'do not guess' instruction)",
                                   lines=6, elem_id="questions")
            with gr.Accordion("Inference parameters and grounding prompt", open=False):
                with gr.Row():
                    max_tokens = gr.Number(4096, label="max_tokens", precision=0, elem_id="max-tokens")
                    temperature = gr.Number(0.7, label="temperature [0, 2]", elem_id="temperature")
                    top_p = gr.Number(0.8, label="top_p (0, 1]", elem_id="top-p")
                    top_k = gr.Number(20, label="top_k (-1 or ≥1)", precision=0, elem_id="top-k")
                    seed = gr.Number(0, label="seed (blank = none)", precision=0, elem_id="seed")
                with gr.Row():
                    thinking = gr.Checkbox(False, label="Native thinking (enable_thinking, budget 512)", elem_id="thinking")
                    repeat = gr.Slider(1, 10, value=1, step=1, label="Repeat each request (variation check)", elem_id="repeat")
                    mode = gr.Radio(list(GROUNDING_MODES), value="prompt", label="Grounding mode", elem_id="grounding-mode")
                template = gr.Textbox(DEFAULT_TEMPLATE, label="Grounding prompt template ({target} is replaced)",
                                      elem_id="grounding-template")
                gr.Markdown("Defaults = official NIM cookbook values. `schema` uses the official `grounding_boxes` "
                            "schema, which requires at least one box (the model cannot answer 'none'); "
                            "`schema_allow_empty` is our variant with minItems 0.")
        category.change(category_questions, category, preset_q)
        add_sel.click(lambda c, cid, s: add_questions(c, cid, s, False), [questions, category, preset_q], questions)
        add_all.click(lambda c, cid, s: add_questions(c, cid, s, True), [questions, category, preset_q], questions)
        clear_q.click(lambda: "", None, questions)
        opts = [targets, questions, mode, template, max_tokens, temperature, top_p, top_k, seed, thinking, repeat]

        with gr.Tabs():
            with gr.Tab("Real vs generated", elem_id="tab-pair"):
                with gr.Row():
                    with gr.Column():
                        real_file = gr.File(label="Real image (PNG / JPEG)", file_types=[".png", ".jpg", ".jpeg"],
                                            elem_id="real-file")
                        with gr.Row():
                            rs = gr.Textbox(label="Scene ID", elem_id="real-scene")
                            rc = gr.Textbox(label="Camera ID", elem_id="real-camera")
                            rt = gr.Textbox(label="Timestamp", elem_id="real-timestamp")
                    with gr.Column():
                        gen_file = gr.File(label="Generated / reconstructed image (PNG / JPEG)",
                                           file_types=[".png", ".jpg", ".jpeg"], elem_id="gen-file")
                        with gr.Row():
                            gs = gr.Textbox(label="Scene ID", elem_id="gen-scene")
                            gc = gr.Textbox(label="Camera ID", elem_id="gen-camera")
                            gt = gr.Textbox(label="Timestamp", elem_id="gen-timestamp")
                pair_btn = gr.Button("Run on both images", variant="primary", elem_id="run-pair")
                p_status = gr.Markdown(elem_id="pair-status")
                with gr.Row():
                    p_real = gr.Image(label="Real — boxes (run 1)", type="filepath", interactive=False, elem_id="pair-real-image")
                    p_gen = gr.Image(label="Generated — boxes (run 1)", type="filepath", interactive=False, elem_id="pair-gen-image")
                p_cmp = gr.Dataframe(headers=CMP_HEADERS, label="Grounding comparison (generated − real)",
                                     interactive=False, wrap=True, elem_id="pair-comparison")
                p_vqa = gr.Dataframe(headers=VQA2_HEADERS, label="VQA answers side by side", interactive=False,
                                     wrap=True, elem_id="pair-vqa",
                                     column_widths=["4%", "9%", "17%", "28%", "28%", "5%", "5%", "4%"])
                with gr.Accordion("Boxes (pixels of each original image)", open=False):
                    p_boxes = gr.Dataframe(headers=BOX_HEADERS, interactive=False, wrap=True, elem_id="pair-boxes")
                with gr.Accordion("Raw requests / responses", open=False):
                    p_raw = gr.JSON(elem_id="pair-raw")
                p_zip = gr.File(label="Download: manifest, CSV, raw responses, annotated images (zip)", elem_id="pair-zip")
                pair_btn.click(run_pair, [real_file, gen_file, rs, rc, rt, gs, gc, gt, *opts],
                               [p_status, p_real, p_gen, p_cmp, p_boxes, p_vqa, p_raw, p_zip])

            with gr.Tab("Single image", elem_id="tab-single"):
                s_file = gr.File(label="Image (PNG / JPEG)", file_types=[".png", ".jpg", ".jpeg"], elem_id="single-file")
                with gr.Row():
                    ss = gr.Textbox(label="Scene ID", elem_id="single-scene")
                    sc = gr.Textbox(label="Camera ID", elem_id="single-camera")
                    st = gr.Textbox(label="Timestamp", elem_id="single-timestamp")
                single_btn = gr.Button("Run", variant="primary", elem_id="run-single")
                s_status = gr.Markdown(elem_id="single-status")
                s_img = gr.Image(label="Boxes (run 1)", type="filepath", interactive=False, elem_id="single-image")
                s_boxes = gr.Dataframe(headers=BOX_HEADERS, label="Boxes (pixels of the original image)",
                                       interactive=False, wrap=True, elem_id="single-boxes")
                s_vqa = gr.Dataframe(headers=VQA1_HEADERS, label="VQA answers", interactive=False, wrap=True,
                                     elem_id="single-vqa")
                with gr.Accordion("Raw requests / responses", open=False):
                    s_raw = gr.JSON(elem_id="single-raw")
                s_zip = gr.File(label="Download (zip)", elem_id="single-zip")
                single_btn.click(run_single, [s_file, ss, sc, st, *opts], [s_status, s_img, s_boxes, s_vqa, s_raw, s_zip])

            with gr.Tab("Saved runs", elem_id="tab-saved"):
                gr.Markdown("Re-display a stored run. Nothing is sent to the model.")
                with gr.Row():
                    saved = gr.Dropdown([], label="Saved run", elem_id="saved-run")
                    gr.Button("Refresh list", size="sm", elem_id="refresh-runs").click(refresh_runs, None, saved)
                show_btn = gr.Button("Show", elem_id="show-saved")
                v_status = gr.Markdown(elem_id="saved-status")
                with gr.Row():
                    v_a = gr.Image(label="Real / single", type="filepath", interactive=False, elem_id="saved-image-a")
                    v_b = gr.Image(label="Generated", type="filepath", interactive=False, elem_id="saved-image-b")
                v_cmp = gr.Dataframe(headers=CMP_HEADERS, interactive=False, wrap=True, elem_id="saved-comparison")
                v_boxes = gr.Dataframe(headers=BOX_HEADERS, interactive=False, wrap=True, elem_id="saved-boxes")
                v_vqa = gr.Dataframe(label="VQA", interactive=False, wrap=True, elem_id="saved-vqa")
                with gr.Accordion("Raw requests / responses", open=False):
                    v_raw = gr.JSON(elem_id="saved-raw")
                v_zip = gr.File(label="Download (zip)", elem_id="saved-zip")
                show_btn.click(show_saved, saved, [v_status, v_a, v_b, v_cmp, v_boxes, v_vqa, v_raw, v_zip])

        with gr.Accordion("Statuses and assumptions", open=False):
            gr.Markdown("\n".join(f"* `{k}` — {v}" for k, v in STATUSES.items())
                        + "\n* `answered` / `truncated` (hit max_tokens) / `empty` / `api_error` — VQA\n\n"
                        + "\n".join(f"* {a}" for a in ASSUMPTIONS))
        demo.load(refresh_runs, None, saved)
    return demo


CSS = """
.gradio-container { max-width: 1500px !important; }
footer { display: none !important; }
"""


def launch_kwargs() -> dict[str, Any]:
    return {"css": CSS}


__all__ = ["build_ui", "launch_kwargs", "backend_markdown", "box_rows", "comparison_rows", "vqa_rows",
           "status_markdown"]
