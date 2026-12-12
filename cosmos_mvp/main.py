"""MVP2 app entry point: check the output directory, show the backend, start Gradio.

  python -m cosmos_mvp.main [--host 127.0.0.1] [--port 7860]

The NIM URL comes from COSMOS_NIM_URL (default http://127.0.0.1:8000). Start the fake
NIM (python -m cosmos_mvp.fake_nim) to develop without a GPU; the page then shows a
FAKE banner.
"""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile

from .config import Settings

log = logging.getLogger("cosmos_mvp")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cosmos 3 Nano Reasoner evaluator (MVP2)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7860)
    ap.add_argument("--max-file-size", default="50mb")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    settings = Settings.from_env()
    try:
        settings.output_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=settings.output_dir):
            pass
    except OSError as exc:
        log.error("output directory %s is not writable: %s", settings.output_dir, exc)
        return 2

    from .client import NimClient
    from .ui import build_ui, launch_kwargs

    client = NimClient(settings.nim_url, settings.request_timeout_s)
    info = client.describe()
    log.info("backend: %s", info.label)
    demo = build_ui(settings, client)
    log.info("serving on http://%s:%s (share disabled, telemetry disabled)", args.host, args.port)
    demo.queue(max_size=16).launch(
        server_name=args.host,
        server_port=args.port,
        share=False,                       # never open a public tunnel
        allowed_paths=[str(settings.output_dir)],
        max_file_size=args.max_file_size,
        show_error=True,
        inbrowser=False,
        pwa=False,
        **launch_kwargs(),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
