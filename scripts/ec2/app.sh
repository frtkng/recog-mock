#!/usr/bin/env bash
# Start / stop / inspect the recog-mock container on the GPU host.
#
#   scripts/ec2/app.sh up         # start (or recreate) and wait until healthy
#   scripts/ec2/app.sh wait       # wait until healthy without touching the container
#                                 # (after a boot, recog-app.service is starting it)
#   scripts/ec2/app.sh down       # stop and remove the container (outputs/ is kept)
#   scripts/ec2/app.sh restart
#   scripts/ec2/app.sh status     # container, HTTP check, scheduled auto-stop
#   scripts/ec2/app.sh logs [N]   # last N log lines (default 100)
#
# Runs ON the host as the app user, from any directory. The image must have been
# built for the checked-out commit (scripts/build_image.sh). At boot the systemd
# unit recog-app.service (installed by scripts/ec2/setup.sh) runs `app.sh up`.
set -euo pipefail
cd "$(dirname "$0")/../.."

GIT_COMMIT="$(git rev-parse HEAD)"
APP_UID="$(id -u)"
APP_GID="$(id -g)"
# The UI shows the power-off time that scripts/ec2/autostop.sh scheduled for this boot.
RECOG_SCHEDULED_STOP="$(cat /run/recog-autostop/stop_at 2>/dev/null || true)"
export GIT_COMMIT APP_UID APP_GID RECOG_SCHEDULED_STOP
SERVICE=recog-mock

# wait_healthy [SECONDS_FOR_THE_CONTAINER_TO_APPEAR]
wait_healthy() {
  local cid="" status="none"
  for _ in $(seq 0 5 "${1:-0}"); do
    cid="$(docker compose ps -q "$SERVICE" 2>/dev/null || true)"
    [ -n "$cid" ] && break
    sleep 5
  done
  [ -n "$cid" ] || { echo "error: container not running" >&2; return 1; }
  # Up to 10 min: after an EC2 stop/start the app took 3.5 min to listen, plus warm-up.
  for _ in $(seq 1 120); do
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
  wait)
    wait_healthy 600
    ;;
  restart)
    docker compose restart "$SERVICE" < /dev/null
    wait_healthy
    ;;
  status)
    docker compose ps --format 'table {{.Name}}\t{{.Image}}\t{{.Status}}' < /dev/null
    curl -s -o /dev/null -w 'GET / -> HTTP %{http_code} in %{time_total}s\n' http://127.0.0.1:7860/ || true
    echo "auto-stop: ${RECOG_SCHEDULED_STOP:-none scheduled (recog-autostop.service not installed?)}"
    ;;
  logs)
    docker compose logs --no-color --tail "${2:-100}" "$SERVICE" < /dev/null
    ;;
  *)
    echo "usage: $0 up|wait|down|restart|status|logs [N]" >&2; exit 2 ;;
esac
