#!/usr/bin/env bash
# Build the AWS GPU image with full provenance.
#
#   scripts/build_image.sh                 # tags recog-mock:<sha> and recog-mock:latest
#   ALLOW_DIRTY=1 scripts/build_image.sh   # build from uncommitted changes (not reproducible)
#
# - GIT_COMMIT : full SHA of HEAD, baked into the image and every manifest.json
# - APP_UID/GID: the current user's ids, so bind-mounted outputs/ and samples/
#                are writable by the container user
# The model revision comes from the Dockerfile default, which a unit test keeps
# equal to app/config.py:PINNED_MODEL_REVISION.
set -euo pipefail
cd "$(dirname "$0")/.."

GIT_COMMIT="$(git rev-parse HEAD)"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  if [ "${ALLOW_DIRTY:-0}" != "1" ]; then
    echo "error: working tree has uncommitted changes; the image would not match ${GIT_COMMIT}." >&2
    echo "       commit first, or set ALLOW_DIRTY=1 for a throwaway build." >&2
    exit 1
  fi
  echo "warning: building from a dirty tree; ${GIT_COMMIT} does not fully describe this image." >&2
fi

APP_UID="$(id -u)"
APP_GID="$(id -g)"
export GIT_COMMIT APP_UID APP_GID

mkdir -p outputs samples

docker build \
  --build-arg GIT_COMMIT="${GIT_COMMIT}" \
  --build-arg APP_UID="${APP_UID}" \
  --build-arg APP_GID="${APP_GID}" \
  -t "recog-mock:${GIT_COMMIT}" \
  -t recog-mock:latest \
  "$@" .

echo "built recog-mock:${GIT_COMMIT} (also tagged latest)"
