#!/usr/bin/env bash
# MVP2 deployment gate on the GPU host. Exit 0 only if everything passes:
#   1. the NIM is ready and is NOT the fake (model id / metadata checked)
#   2. a real grounding + VQA request on a pinned public image succeeds through the CLI
#   3. the unit tests pass inside the app image
# Runs ON the host as the app user (recog-aws.sh smoke with HOST_SMOKE_SCRIPT set).
set -euo pipefail
cd "$(dirname "$0")/../../.."
S=cosmos_mvp/ops/ec2/stack.sh

echo "== NIM ready"
"$S" wait-nim 1800

echo "== backend (must be the real Cosmos3 Reasoner)"
"$S" run python -c '
import json, sys
from cosmos_mvp.client import NimClient
info = NimClient("http://nim:8000").describe()
print(json.dumps({"model": info.model, "ready": info.ready, "fake": info.fake,
                  "model_type": (info.metadata or {}).get("model_type")}))
sys.exit(0 if info.reachable and info.ready and not info.fake else 1)'

echo "== public sample images (SHA-256 verified)"
"$S" run python -m cosmos_mvp.samples fetch --dir /app/outputs/samples

echo "== real inference through the CLI (grounding + VQA)"
"$S" run python -m cosmos_mvp.cli --nim-url http://nim:8000 --out /app/outputs/smoke \
  single /app/outputs/samples/niigata_road.jpg --targets "traffic sign" --preset rsm.crosswalk > /tmp/smoke.json
cat /tmp/smoke.json
python3 -c 'import json,sys; d=json.load(open("/tmp/smoke.json")); sys.exit(0 if not d["fake"] and "api_error" not in d["statuses"] else 1)'

echo "== unit tests inside the app image"
"$S" run python -m pytest -q -p no:cacheprovider -o addopts="" cosmos_mvp/tests
echo "smoke: all passed for commit $(git rev-parse HEAD)"
