#!/usr/bin/env bash
# Start / stop / inspect the recog-mock container on the GPU host.
#
#   scripts/ec2/app.sh up         # start (or recreate) and wait until healthy
#   scripts/ec2/app.sh down       # stop and remove the container (outputs/ is kept)
#   scripts/ec2/app.sh restart
#   scripts/ec2/app.sh status
#   scripts/ec2/app.sh logs [N]   # last N log lines (default 100)
#
# Runs ON the host as the app user, from any directory. The image must have been
# built for the checked-out commit (scripts/build_image.sh).
set -euo pipefail
cd "$(dirname "$0")/../.."

GIT_COMMIT="$(git rev-parse HEAD)"
APP_UID="$(id -u)"
APP_GID="$(id -g)"
export GIT_COMMIT APP_UID APP_GID
SERVICE=recog-mock

wait_healthy() {
  local cid status
  cid="$(docker compose ps -q "$SERVICE")"
  [ -n "$cid" ] || { echo "error: container not running" >&2; return 1; }
  for _ in $(seq 1 60); do
    status="$(docker inspect -f '{{.State.Health.Status}}' "$cid" 2>/dev/null || echo gone)"
    case "$status" in
      healthy) echo "healthy: http://127.0.0.1:7860 (commit $GIT_COMMIT)"; return 0 ;;
      gone|unhealthy) break ;;
    esac
    sleep 5
  done
  echo "error: container did not become healthy (status: $status)" >&2
  docker compose logs --no-color --tail 40 "$SERVICE" >&2 || true
  return 1
}

case "${1:-status}" in
  up)
    docker image inspect "recog-mock:${GIT_COMMIT}" > /dev/null 2>&1 \
      || { echo "error: image recog-mock:${GIT_COMMIT} not built; run scripts/build_image.sh" >&2; exit 1; }
    docker compose up -d --force-recreate < /dev/null
    wait_healthy
    ;;
  down)
    docker compose down < /dev/null
    ;;
  restart)
    docker compose restart "$SERVICE" < /dev/null
    wait_healthy
    ;;
  status)
    docker compose ps --format 'table {{.Name}}\t{{.Image}}\t{{.Status}}' < /dev/null
    curl -s -o /dev/null -w 'GET / -> HTTP %{http_code} in %{time_total}s\n' http://127.0.0.1:7860/ || true
    ;;
  logs)
    docker compose logs --no-color --tail "${2:-100}" "$SERVICE" < /dev/null
    ;;
  *)
    echo "usage: $0 up|down|restart|status|logs [N]" >&2; exit 2 ;;
esac
