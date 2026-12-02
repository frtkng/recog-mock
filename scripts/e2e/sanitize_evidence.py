#!/usr/bin/env python3
"""Strip environment-specific values from text evidence before it goes into the public repo.

    python scripts/e2e/sanitize_evidence.py IN_FILE OUT_FILE [--user NAME ...]

Replaces AWS resource ids (instance / SG / VPC / subnet / volume / ENI), standalone
12-digit numbers (account ids), private host names, IPv4 addresses other than
loopback / any, GPU UUIDs, Session Manager session ids and the given user / profile
names; drops terminal broadcast lines (they carry the host name). It is a safety
net, not a guarantee -- still read the result (and look at screenshots) before
committing. Images are not handled.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

RULES = [
    (re.compile(r"\b(i|sg|vpc|subnet|vol|eni|snap|igw|rtb|acl)-[0-9a-f]{8,17}\b"), r"\1-<id>"),
    (re.compile(r"(^|[^0-9A-Za-z])\d{12}(?=[^0-9A-Za-z]|$)"), r"\1************"),
    (re.compile(r"\bip-\d{1,3}-\d{1,3}-\d{1,3}-\d{1,3}\b"), "ip-<private>"),
    (re.compile(r"\bGPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"), "GPU-<uuid>"),
    (re.compile(r"/tmp/claude-[^\s'\"]+"), "<scratch>"),
]
IPV4 = re.compile(r"\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b")
KEEP_IPS = {"127.0.0.1", "0.0.0.0"}
DROP_LINE = re.compile(r"Broadcast message from|going down for poweroff|Starting session with SessionId|"
                       r"Exiting session with sessionId")


def _ip_repl(m: re.Match, line: str) -> str:
    """Mask an IPv4 address, but not version strings such as ==5.1.0.95 or v1.2.3.4."""
    ip = m.group(0)
    before = line[max(0, m.start() - 1):m.start()]
    after = line[m.end():m.end() + 2]
    if ip in KEEP_IPS or any(int(o) > 255 for o in m.groups()) or before in ("=", "v", "-", ".") \
            or (after[:1] == "." and after[1:2].isdigit()):
        return ip
    return "<ip>"


def sanitize(text: str, users: list[str]) -> str:
    out = []
    for line in text.splitlines():
        if DROP_LINE.search(line):
            continue
        for pat, repl in RULES:
            line = pat.sub(repl, line)
        line = IPV4.sub(lambda m: _ip_repl(m, line), line)
        for u in users:
            # session ids look like <iam-user>-<random>; user names also appear in paths
            line = re.sub(rf"\b{re.escape(u)}-[a-z0-9]{{20,}}\b", "<session-id>", line)
            line = re.sub(rf"(?<![A-Za-z0-9]){re.escape(u)}(?![A-Za-z0-9])", "<user>", line)
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--user", action="append", default=[], help="user / profile name to replace (repeatable)")
    args = ap.parse_args(argv)
    text = Path(args.src).read_text(encoding="utf-8", errors="replace").replace("\r", "")
    Path(args.dst).parent.mkdir(parents=True, exist_ok=True)
    Path(args.dst).write_text(sanitize(text, args.user), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
