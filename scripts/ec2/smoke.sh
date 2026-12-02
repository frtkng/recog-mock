#!/usr/bin/env bash
# Deployment gate on the GPU host: sample inputs, GPU smoke test, in-image unit tests.
#
# Runs ON the host as the app user. Exit code 0 only if everything passes.
# The service container does not need to be running; each step uses a throwaway
# `docker compose run` container with the same image, mounts and GPU reservation.
set -euo pipefail
cd "$(dirname "$0")/../.."

GIT_COMMIT="$(git rev-parse HEAD)"
APP_UID="$(id -u)"
APP_GID="$(id -g)"
export GIT_COMMIT APP_UID APP_GID
# -T and </dev/null: without them `docker compose run` reads this script's stdin
# when it is piped in (e.g. over SSM) and the remaining steps silently vanish.
run() { docker compose run --rm -T recog-mock "$@" < /dev/null; }

echo "== sample inputs (pinned public image, SHA-256 verified)"
if ! run python scripts/prepare_smoke_samples.py --check > /dev/null 2>&1; then
  run python scripts/prepare_smoke_samples.py
fi
run python scripts/prepare_smoke_samples.py --check

echo "== GPU smoke test"
run python scripts/smoke_test.py --device cuda

echo "== unit tests inside the image"
run python -m pytest -q -p no:cacheprovider -o addopts=""
echo "smoke: all passed for commit $GIT_COMMIT"
