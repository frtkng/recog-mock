#!/usr/bin/env python3
"""Entry point: load the model once, then serve the Gradio UI.

The model is loaded *before* the server starts listening, so the first request
does not pay for it and a weight-loading failure is a startup failure rather
than a confusing in-UI error.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

# Must precede the gradio import; app/__init__ sets the telemetry opt-outs.
import app  # noqa: F401
from app.config import APP_NAME, APP_VERSION, InferenceConfig, app_git_info, offline_settings
from app.detector import load_detector
from app.housekeeping import (
    OutputDirError,
    check_writable,
    output_retention_days,
    purge_old_runs,
    scheduled_stop,
    upload_cache_policy,
)
from app.report import OUTPUT_ROOT

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"

_TRUE = {"1", "true", "yes", "on"}


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in _TRUE


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="RT-DETRv2-L recognition agreement evaluator (real vs NuRec-generated video)",
    )
    parser.add_argument("--host", default=os.environ.get("RECOG_HOST", "127.0.0.1"),
                        help="bind address (default 127.0.0.1; use 0.0.0.0 behind a reverse proxy)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("RECOG_PORT", "7860")))
    parser.add_argument("--device", default=os.environ.get("RECOG_DEVICE", "auto"),
                        choices=["auto", "cpu", "cuda", "cuda:0", "cuda:1"],
                        help="inference device (default auto: CUDA when available)")
    parser.add_argument("--batch-size", type=int, default=int(os.environ.get("RECOG_BATCH_SIZE", "8")),
                        help="frames per forward pass (default 8)")
    parser.add_argument("--require-gpu", action="store_true", default=_env_flag("RECOG_REQUIRE_GPU"),
                        help="refuse to start unless inference runs on CUDA "
                             "(default on in the Docker image via RECOG_REQUIRE_GPU=1)")
    parser.add_argument("--auth", default=os.environ.get("RECOG_AUTH", ""),
                        help="optional 'user:password' basic auth")
    parser.add_argument("--max-file-size", default=os.environ.get("RECOG_MAX_FILE_SIZE", "2gb"),
                        help="upload size cap (default 2gb)")
    parser.add_argument("--log-level", default=os.environ.get("RECOG_LOG_LEVEL", "INFO"))
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=getattr(logging, args.log_level.upper(), logging.INFO), format=LOG_FORMAT)
    log = logging.getLogger("main")

    # Fail fast on an unwritable output directory -- before minutes of model loading.
    try:
        check_writable(OUTPUT_ROOT)
    except OutputDirError as exc:
        log.error("%s", exc)
        return 3
    purge_old_runs(OUTPUT_ROOT, output_retention_days())

    git = app_git_info()
    log.info("app %s git=%s (source=%s, dirty=%s)", APP_VERSION, git["commit"], git["source"], git["dirty"])
    log.info("network: %s", offline_settings())
    if scheduled_stop():
        log.info("host auto-stop scheduled at %s (shown in the page header)", scheduled_stop())

    if args.require_gpu and args.device == "cpu":
        log.error("--require-gpu conflicts with --device cpu")
        return 2

    cfg = InferenceConfig(device=args.device, batch_size=args.batch_size)

    log.info("loading %s@%s on device=%s ...", cfg.model_id, cfg.revision, cfg.device)
    try:
        detector = load_detector(cfg)
    except RuntimeError as exc:
        # resolve_device("cuda") raises when CUDA is unavailable.
        log.error("model load failed: %s", exc)
        if args.require_gpu:
            log.error(
                "GPU is required in this deployment (--require-gpu / RECOG_REQUIRE_GPU=1); "
                "CPU fallback is disabled. Check `nvidia-smi` on the host and that the "
                "container was started with GPU access (docker compose GPU reservation "
                "or `docker run --gpus all`)."
            )
        return 2
    info = detector.resolved_info()
    log.info("model ready: device=%s (%s), target=%s id=%s",
             info["device"], info["device_name"], info["target_class"], info["target_label_id"])

    if args.require_gpu and not str(info["device"]).startswith("cuda"):
        log.error("--require-gpu was given but inference resolved to %s", info["device"])
        return 2
    if not str(info["device"]).startswith("cuda"):
        log.warning("running on CPU — video evaluation will be slow. Pass --device cuda on a GPU host.")

    # Before listening, so the first user request is not the slow one (see warmup()).
    if os.environ.get("RECOG_WARMUP", "1").strip().lower() not in {"0", "false", "no", "off"}:
        seconds = detector.warmup()
        log.info("warm-up inference (1 frame + batch of %d) on %s: %.2fs",
                 args.batch_size, info["device"], seconds)

    from app.ui import build_ui, launch_kwargs

    demo = build_ui(detector, delete_cache=upload_cache_policy())
    auth = None
    if args.auth:
        user, _, password = args.auth.partition(":")
        if not password:
            log.error("--auth must look like 'user:password'")
            return 2
        auth = (user, password)

    log.info("serving on http://%s:%s (share disabled, telemetry disabled)", args.host, args.port)
    demo.queue(max_size=16).launch(
        server_name=args.host,
        server_port=args.port,
        share=False,              # requirement: never open a public tunnel
        auth=auth,
        max_file_size=args.max_file_size,
        show_error=True,
        inbrowser=False,
        pwa=False,
        **launch_kwargs(),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
