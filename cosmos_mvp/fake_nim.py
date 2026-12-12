"""Fake Cosmos3 Reasoner NIM for development and tests (stdlib HTTP server).

It runs no model. Every answer says so ("[FAKE NIM]"), the model id contains "FAKE"
and /v1/metadata has ``"fake": true`` -- the app shows a red FAKE banner, stamps saved
images and records ``"fake": true`` in every manifest. Never report its output as a
Cosmos result.

Deterministic scenarios, selected by words in the grounding target / question, let
tests reach every parse status without a GPU:

  target contains "nothing"  -> []                     (none_detected)
  "absent"                   -> "There is no X ..."     (absent_answer)
  "unsure"                   -> "I cannot determine..." (unable)
  "garbage"                  -> text without JSON       (parse_error)
  "pixels"                   -> box outside 0..1000     (parse_error, not converted)
  "error500" / "error422"    -> HTTP 500 / 422          (api_error)
  "slow"                     -> sleeps 2 s
  "two"                      -> two boxes
  "truncate"                 -> an unfinished box list, finish_reason "length" (truncated)
  otherwise                  -> one box derived from the image hash (stable per image)

  python -m cosmos_mvp.fake_nim --port 8000
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL_ID = "FAKE-cosmos3-nano-reasoner"
MARK = "[FAKE NIM]"


def _image_digest(body: dict) -> str:
    try:
        url = body["messages"][0]["content"][0]["image_url"]["url"]
        return hashlib.sha256(base64.b64decode(url.split(",", 1)[1])).hexdigest()
    except Exception:  # noqa: BLE001
        return "0" * 64


def _prompt(body: dict) -> str:
    try:
        return next(c["text"] for c in body["messages"][0]["content"] if c.get("type") == "text")
    except Exception:  # noqa: BLE001
        return ""


def answer(body: dict) -> tuple[int, dict | str]:
    prompt = _prompt(body)
    low = prompt.lower()
    if "error500" in low:
        return 500, {"detail": f"{MARK} simulated internal error"}
    if "error422" in low:
        return 422, {"detail": f"{MARK} simulated media validation error"}
    if "slow" in low:
        time.sleep(2)
    m = re.search(r"bounding box of every (.+?) in the image", prompt) or re.search(r"bounding box of (.+?)[.]", prompt)
    if m or "bounding box" in low:
        target = m.group(1) if m else "object"
        digest = _image_digest(body)
        a, b = int(digest[:3], 16) % 500, int(digest[3:6], 16) % 500
        if "nothing" in low:
            content = "[]"
        elif "absent" in low:
            content = f"{MARK} There is no {target} in the image."
        elif "unsure" in low:
            content = f"{MARK} I cannot determine that from this image."
        elif "garbage" in low:
            content = f"{MARK} Here are some boxes, roughly in the middle."
        elif "pixels" in low:
            content = json.dumps([{"bbox_2d": [100, 200, 1500, 900], "label": target}])
        elif "truncate" in low:
            content = "[" + ", ".join([json.dumps({"bbox_2d": [a, b, a + 10, b + 10], "label": target})] * 50)
            return 200, {"id": "chatcmpl-fake", "object": "chat.completion", "created": int(time.time()), "model": MODEL_ID,
                         "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                                      "finish_reason": "length"}], "usage": {"completion_tokens": 4096}}
        elif "two" in low:
            content = json.dumps([{"bbox_2d": [a, b, a + 200, b + 300], "label": target},
                                  {"bbox_2d": [a + 250, b, a + 400, b + 250], "label": target}])
        else:
            content = "```json\n" + json.dumps([{"bbox_2d": [a, b, a + 300, b + 400], "label": target}]) + "\n```"
    else:
        q = prompt.split("\n", 1)[0]
        content = f"{MARK} No model was run. This placeholder answers: {q}"
        if (body.get("chat_template_kwargs") or {}).get("enable_thinking"):
            content = f"<think>{MARK} fake reasoning</think>\n{content}"
    return 200, {
        "id": "chatcmpl-fake", "object": "chat.completion", "created": int(time.time()), "model": MODEL_ID,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "FakeNIM/1"

    def log_message(self, fmt, *args):  # quiet
        pass

    def _send(self, status: int, payload) -> None:
        data = (json.dumps(payload) if not isinstance(payload, str) else payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        routes = {
            "/v1/health/ready": {"object": "health.response", "message": f"{MARK} ready", "status": "ready"},
            "/v1/health/live": {"object": "health.response", "status": "live"},
            "/v1/models": {"object": "list", "data": [{"id": MODEL_ID, "object": "model", "owned_by": "fake"}]},
            "/v1/metadata": {"fake": True, "model_type": "reasoner", "inference_endpoint": "/v1/chat/completions",
                             "note": f"{MARK} no model is loaded"},
            "/v1/manifest": {"fake": True},
            "/v1/version": {"release": "fake", "api": "v1"},
        }
        if self.path in routes:
            self._send(200, routes[self.path])
        else:
            self._send(404, {"detail": "not found"})

    def do_POST(self):  # noqa: N802
        if self.path != "/v1/chat/completions":
            self._send(404, {"detail": "not found"})
            return
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            self._send(400, {"detail": "invalid JSON"})
            return
        status, payload = answer(body)
        self._send(status, payload)


def serve(host: str = "127.0.0.1", port: int = 0) -> tuple[ThreadingHTTPServer, threading.Thread]:
    """Start in a background thread (tests); port 0 picks a free port."""
    httpd = ThreadingHTTPServer((host, port), Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, t


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    print(f"{MARK} listening on http://{a.host}:{a.port} (model id {MODEL_ID}); not a real model")
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
