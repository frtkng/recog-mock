#!/usr/bin/env bash
# Prepare a GPU host and start recog-mock at a given git ref. Idempotent.
#
# Also installs two boot-time systemd units, so the host behaves the same however
# it is started (recog-aws.sh connect / start, the AWS console, ...):
#   recog-autostop.service  power off at AUTO_STOP_AT (scripts/ec2/autostop.sh)
#   recog-app.service       start the app container (scripts/ec2/app.sh up)
#
# Runs ON the host as the app user (on the DLAMI: ubuntu, member of the docker
# group). scripts/aws/recog-aws.sh deploy sends this file over SSM; on any other
# GPU host run it directly:
#
#   REPO_URL=https://github.com/<org>/recog-mock.git GIT_REF=<sha-or-branch> scripts/ec2/setup.sh
#
# Requires: NVIDIA driver, Docker with the nvidia runtime (NVIDIA Container
# Toolkit), docker compose v2, git, passwordless sudo (for the systemd units),
# outbound HTTPS for the build (PyPI, Hugging Face, Docker Hub). The running
# container needs no network.
#
# Auto-stop settings (defaults: 22:00 Asia/Tokyo, 2 h after a late boot) come from
# AUTO_STOP_AT / AUTO_STOP_TZ / AUTO_STOP_LATE_HOURS; see scripts/ec2/autostop.sh.
set -euo pipefail
: "${REPO_URL:?set REPO_URL}"
: "${GIT_REF:?set GIT_REF (commit SHA preferred)}"
APP_DIR="${APP_DIR:-$HOME/recog-mock}"

echo "== host"
sudo -n true 2>/dev/null \
  || { echo "error: passwordless sudo is needed to install the boot-time units (auto-stop, app start)" >&2; exit 1; }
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

echo "== boot-time units"
sudo env AUTO_STOP_AT="${AUTO_STOP_AT:-22:00}" AUTO_STOP_TZ="${AUTO_STOP_TZ:-Asia/Tokyo}" \
  AUTO_STOP_LATE_HOURS="${AUTO_STOP_LATE_HOURS:-2}" bash scripts/ec2/autostop.sh --install
sudo tee /etc/systemd/system/recog-app.service > /dev/null <<UNIT
[Unit]
Description=recog-mock app container (scripts/ec2/app.sh up)
Requires=docker.service
After=docker.service network-online.target recog-autostop.service
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
User=$(id -un)
ExecStart=$APP_DIR/scripts/ec2/app.sh up
TimeoutStartSec=900

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable recog-app.service > /dev/null 2>&1

echo "== start"
"$APP_DIR/scripts/ec2/app.sh" up
