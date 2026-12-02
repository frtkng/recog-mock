#!/usr/bin/env bash
# Prepare a GPU host and start recog-mock at a given git ref. Idempotent.
#
# Runs ON the host as the app user (on the DLAMI: ubuntu, member of the docker
# group). scripts/aws/recog-aws.sh deploy sends this file over SSM; on any other
# GPU host run it directly:
#
#   REPO_URL=https://github.com/<org>/recog-mock.git GIT_REF=<sha-or-branch> scripts/ec2/setup.sh
#
# Requires: NVIDIA driver, Docker with the nvidia runtime (NVIDIA Container
# Toolkit), docker compose v2, git, outbound HTTPS for the build (PyPI, Hugging
# Face, Docker Hub). The running container needs no network.
set -euo pipefail
: "${REPO_URL:?set REPO_URL}"
: "${GIT_REF:?set GIT_REF (commit SHA preferred)}"
APP_DIR="${APP_DIR:-$HOME/recog-mock}"

echo "== host"
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader
docker info --format '{{json .Runtimes}}' | grep -q nvidia \
  || { echo "error: docker has no nvidia runtime (install the NVIDIA Container Toolkit)" >&2; exit 1; }
docker compose version --short
df -h / | tail -1

echo "== source"
if [ ! -d "$APP_DIR/.git" ]; then
  git clone -q "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"
git fetch -q --prune origin
if commit="$(git rev-parse --verify -q "origin/${GIT_REF}^{commit}")"; then :; else
  commit="$(git rev-parse --verify "${GIT_REF}^{commit}")"
fi
git checkout -q --detach "$commit"
echo "checked out $commit"

echo "== build"
start=$(date +%s)
if ! scripts/build_image.sh > "$HOME/build.log" 2>&1; then
  tail -40 "$HOME/build.log"; exit 1
fi
echo "built in $(( $(date +%s) - start ))s ($(tail -1 "$HOME/build.log"))"

echo "== start"
"$APP_DIR/scripts/ec2/app.sh" up
