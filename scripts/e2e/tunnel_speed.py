#!/usr/bin/env python3
"""Measure what the browser path can move: page latency, upload and download speed.

Uses only the app's own endpoints, so it measures exactly the user's path
(client -> localhost tunnel -> instance -> container) and needs no extra server:

* GET /                          page latency (3x)
* POST /gradio_api/upload        random bytes, as a browser upload does
* GET /gradio_api/file=<path>    the same bytes back, SHA-256 checked

Standard library only, so it runs from WSL (python3) and from the portable
Windows Python alike. The uploaded random files land in the app's upload cache
and are removed by its TTL (RECOG_UPLOAD_TTL_SEC).

    python tunnel_speed.py --url http://localhost:7860 --sizes 1,5 --label wsl-before --out speed.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import time
import urllib.parse
import urllib.request
import uuid


def timed(fn):
    t0 = time.perf_counter()
    out = fn()
    return out, time.perf_counter() - t0


def upload(base: str, data: bytes, timeout: float) -> tuple[str, float]:
    boundary = uuid.uuid4().hex
    name = f"speedtest-{len(data)}.bin"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{name}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"{base}/gradio_api/upload", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    resp, s = timed(lambda: urllib.request.urlopen(req, timeout=timeout).read())
    return json.loads(resp)[0], s


def download(base: str, server_path: str, timeout: float) -> tuple[bytes, float]:
    url = f"{base}/gradio_api/file={urllib.parse.quote(server_path)}"
    return timed(lambda: urllib.request.urlopen(url, timeout=timeout).read())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://localhost:7860")
    ap.add_argument("--sizes", default="1,5", help="MB, comma separated")
    ap.add_argument("--label", default="")
    ap.add_argument("--timeout", type=float, default=900)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    base = args.url.rstrip("/")

    result = {"label": args.label, "client": f"{platform.system()} {platform.release()}",
              "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "page_latency_s": [], "transfers": []}
    for _ in range(3):
        _, s = timed(lambda: urllib.request.urlopen(base + "/", timeout=args.timeout).read())
        result["page_latency_s"].append(round(s, 3))
    print(f"[{args.label}] GET / : {result['page_latency_s']} s", flush=True)

    for mb in (float(x) for x in args.sizes.split(",")):
        data = os.urandom(int(mb * 1024 * 1024))
        path, up_s = upload(base, data, args.timeout)
        back, down_s = download(base, path, args.timeout)
        ok = hashlib.sha256(back).digest() == hashlib.sha256(data).digest()
        row = {"mb": mb, "upload_s": round(up_s, 3), "upload_kbps": round(len(data) / 1024 / up_s, 1),
               "download_s": round(down_s, 3), "download_kbps": round(len(back) / 1024 / down_s, 1),
               "sha256_match": ok}
        result["transfers"].append(row)
        print(f"[{args.label}] {mb:g} MB: up {row['upload_kbps']} KB/s ({up_s:.1f}s), "
              f"down {row['download_kbps']} KB/s ({down_s:.1f}s), sha256 {'ok' if ok else 'MISMATCH'}", flush=True)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
    return 0 if all(r["sha256_match"] for r in result["transfers"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
