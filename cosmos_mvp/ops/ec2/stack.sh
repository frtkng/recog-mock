#!/usr/bin/env bash
# Start / stop / inspect the MVP2 stack (NIM + app) on the GPU host.
#
#   stack.sh up             start the NIM (and the app when its image is built for
#                           the checked-out commit); wait for the app page only
#   stack.sh wait           wait for the app page (after a boot recog-mvp2.service starts it)
#   stack.sh wait-nim [SEC] wait until the NIM reports ready (default 3600 s)
#   stack.sh down           stop and remove the containers (cache and outputs are kept)
#   stack.sh status         containers, app / NIM health, GPU memory, scheduled auto-stop
#   stack.sh logs [nim|app] [N]
#   stack.sh nim-info       NIM provenance: /v1/metadata, /v1/manifest, /v1/models, /v1/version
#   stack.sh run CMD...     run CMD in a throw-away app container on the stack network
#                           (CLI, tests; the NIM is http://nim:8000 there)
#   stack.sh nim-env [K=V ...|--reset]  MVP2.1: NIM setting overrides (e.g.
#                           NIM_ENABLE_KV_CACHE_REUSE=false); applied by the next `up`
#   stack.sh restart-nim    recreate the NIM container (a cold start; model from the cache)
#
# Runs ON the host as the app user (from any directory). The NGC API key is read from
# SSM Parameter Store (instance role) for `up` only and handed to the NIM container
# through the environment of the compose process; it is never written to disk here.
set -euo pipefail
cd "$(dirname "$0")/../../.."
HOST_DIR="${MVP2_HOST_DIR:-$HOME/recog-mvp2}"
[ -f "$HOST_DIR/host.env" ] || { echo "error: $HOST_DIR/host.env missing; run setup.sh first" >&2; exit 1; }
set -a
# shellcheck disable=SC1091
. cosmos_mvp/ops/nim.conf
# shellcheck disable=SC1091
. "$HOST_DIR/host.env"
set +a
OVERRIDES="$HOST_DIR/nim-overrides.env"
if [ -s "$OVERRIDES" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$OVERRIDES"
  set +a
  COSMOS_NIM_CONFIG="$(grep -v '^#' "$OVERRIDES" | tr '\n' ' ' | sed 's/ *$//')"
  # a precision override needs the profile pin lifted
  if grep -q '^NIM_PRECISION=' "$OVERRIDES"; then NIM_MODEL_PROFILE=""; fi
else
  COSMOS_NIM_CONFIG=default
fi
export COSMOS_NIM_CONFIG
for v in NIM_PRECISION NIM_MODEL_PROFILE NIM_IMAGE_DIGEST; do [ -n "${!v:-}" ] || unset "$v"; done
GIT_COMMIT="$(git rev-parse HEAD)"
APP_UID="$(id -u)"
APP_GID="$(id -g)"
RECOG_SCHEDULED_STOP="$(cat /run/recog-autostop/stop_at 2>/dev/null || true)"
HOST_GPU_INFO="$(nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader 2>/dev/null | head -1 || true)"
export GIT_COMMIT APP_UID APP_GID RECOG_SCHEDULED_STOP HOST_GPU_INFO

# -T-free, but never let compose read this script's stdin (it arrives over SSM).
dc() { docker compose -f cosmos_mvp/ops/compose.yml "$@" < /dev/null; }
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$1" 2>/dev/null || true; }
app_built() { docker image inspect "recog-mvp2-app:$GIT_COMMIT" > /dev/null 2>&1; }

wait_app() {
  app_built || { echo "app image recog-mvp2-app:$GIT_COMMIT not built: NIM only"; return 0; }
  local c=000
  for _ in $(seq 1 "$(( ${1:-300} / 5 ))"); do
    c="$(code http://127.0.0.1:7860/)"
    [ "$c" = 200 ] && { echo "app: http://127.0.0.1:7860 (commit $GIT_COMMIT)"; return 0; }
    sleep 5
  done
  echo "error: app did not answer (HTTP $c)" >&2
  dc logs --no-color --tail 40 app >&2 || true
  return 1
}

wait_nim() {
  local t0 c=000; t0="$(date +%s)"
  while [ $(( $(date +%s) - t0 )) -lt "${1:-3600}" ]; do
    c="$(code http://127.0.0.1:8000/v1/health/ready)"
    [ "$c" = 200 ] && { echo "nim: ready after $(( $(date +%s) - t0 ))s of waiting"; return 0; }
    [ -n "$(dc ps -q nim 2>/dev/null)" ] || { echo "error: NIM container is not running" >&2; dc logs --no-color --tail 60 nim >&2; return 1; }
    sleep 10
  done
  echo "error: NIM not ready after ${1:-3600}s (HTTP $c)" >&2
  dc logs --no-color --tail 60 nim >&2 || true
  return 1
}

case "${1:-status}" in
  up)
    NGC_API_KEY="$(aws ssm get-parameter --region "$AWS_REGION" --name "$NGC_KEY_PARAM" --with-decryption \
                   --query Parameter.Value --output text 2>/dev/null)" \
      || { echo "error: cannot read $NGC_KEY_PARAM (instance role / parameter missing?)" >&2; exit 1; }
    export NGC_API_KEY
    services=nim
    app_built && services="nim app"
    # shellcheck disable=SC2086
    dc up -d $services
    unset NGC_API_KEY
    echo "nim: starting in the background (first start downloads the model; stack.sh wait-nim)"
    wait_app 300
    ;;
  wait)     wait_app 600 ;;
  wait-nim) wait_nim "${2:-3600}" ;;
  down)     dc down ;;
  status)
    dc ps --format 'table {{.Service}}\t{{.Image}}\t{{.Status}}'
    echo "app  GET /                -> HTTP $(code http://127.0.0.1:7860/)"
    echo "nim  GET /v1/health/ready -> HTTP $(code http://127.0.0.1:8000/v1/health/ready)"
    nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu --format=csv,noheader || true
    free -g | sed -n 2p
    df -h / | tail -1
    du -sh "$NIM_CACHE_DIR" 2>/dev/null || true
    echo "auto-stop: ${RECOG_SCHEDULED_STOP:-none scheduled}"
    ;;
  logs)
    dc logs --no-color --tail "${3:-100}" "${2:-nim}"
    ;;
  nim-info)
    for p in /v1/metadata /v1/manifest /v1/models /v1/version; do
      echo "== GET $p"; curl -s --max-time 10 "http://127.0.0.1:8000$p"; echo
    done
    echo "== image"; docker image inspect -f '{{index .RepoDigests 0}} {{.Created}}' "$NIM_IMAGE"
    ;;
  nim-env)
    shift
    if [ "${1:-}" = "--reset" ]; then rm -f "$OVERRIDES"; echo "nim overrides cleared"; exit 0; fi
    : > "$OVERRIDES.tmp"
    for kv in "$@"; do
      case "$kv" in
        NIM_ENABLE_KV_CACHE_REUSE=*|NIM_SPECULATIVE_METHOD=*|NIM_ENABLE_WARMUP=*|NIM_DISABLE_MM_PREPROCESSOR_CACHE=*|NIM_PRECISION=*)
          echo "$kv" >> "$OVERRIDES.tmp" ;;
        *) echo "error: $kv is not an allowed override" >&2; rm -f "$OVERRIDES.tmp"; exit 2 ;;
      esac
    done
    mv "$OVERRIDES.tmp" "$OVERRIDES"; echo "nim overrides: $(tr '\n' ' ' < "$OVERRIDES")(run: stack.sh up)"
    ;;
  restart-nim)
    NGC_API_KEY="$(aws ssm get-parameter --region "$AWS_REGION" --name "$NGC_KEY_PARAM" --with-decryption \
                   --query Parameter.Value --output text 2>/dev/null)" \
      || { echo "error: cannot read $NGC_KEY_PARAM" >&2; exit 1; }
    export NGC_API_KEY
    dc up -d --force-recreate nim
    unset NGC_API_KEY
    echo "nim: recreated (config: $COSMOS_NIM_CONFIG); stack.sh wait-nim"
    ;;
  run)
    shift
    app_built || { echo "error: app image recog-mvp2-app:$GIT_COMMIT not built" >&2; exit 1; }
    dc run --rm -T --no-deps app "$@"
    ;;
  *)
    echo "usage: $0 up|wait|wait-nim [SEC]|down|status|logs [nim|app] [N]|nim-info|run CMD..." >&2; exit 2 ;;
esac
