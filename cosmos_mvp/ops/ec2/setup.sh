#!/usr/bin/env bash
# Prepare the MVP2 GPU host (Cosmos 3 Nano Reasoner NIM + evaluation app) at a git
# ref. Idempotent. Runs ON the host as the app user (DLAMI: ubuntu); sent over SSM by
#
#   RECOG_AWS_ENV=deploy/aws-mvp2.env scripts/aws/recog-aws.sh deploy
#
# (HOST_SETUP_SCRIPT=cosmos_mvp/ops/ec2/setup.sh). Steps: host checks, checkout,
# NIM image pull (NGC key read from SSM Parameter Store, docker logout right after),
# app image build, boot-time units (auto-stop from MVP1, recog-mvp2.service), start.
# The model itself is downloaded by the NIM on its first start into the host cache
# ($MVP2_HOST_DIR/nim-cache) and reused after that.
set -euo pipefail
: "${REPO_URL:?set REPO_URL}"
: "${GIT_REF:?set GIT_REF (commit SHA preferred)}"
: "${NGC_KEY_PARAM:?set NGC_KEY_PARAM (SSM parameter with the NGC API key)}"
: "${AWS_REGION:?set AWS_REGION}"
APP_DIR="${APP_DIR:-$HOME/recog-mock}"
HOST_DIR="${MVP2_HOST_DIR:-$HOME/recog-mvp2}"

echo "== host"
sudo -n true 2>/dev/null \
  || { echo "error: passwordless sudo is needed for the boot-time units" >&2; exit 1; }
nvidia-smi --query-gpu=name,driver_version,memory.total,compute_cap --format=csv,noheader
drv="$(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -1)"
if [ "${drv%%.*}" -lt 580 ]; then
  echo "error: NVIDIA driver $drv; the Cosmos3 NIM ships CUDA 13.0 user space (driver >= 580," \
       "NVIDIA recommends 595.58.03 or newer)" >&2
  exit 1
fi
docker info --format '{{json .Runtimes}}' | grep -q nvidia \
  || { echo "error: docker has no nvidia runtime (install the NVIDIA Container Toolkit)" >&2; exit 1; }
echo "docker $(docker version --format '{{.Server.Version}}'), compose $(docker compose version --short)"
free -g | sed -n 2p
df -h / | tail -1

echo "== source"
[ -d "$APP_DIR/.git" ] || git clone -q "$REPO_URL" "$APP_DIR"
cd "$APP_DIR"
git fetch -q --prune origin
if commit="$(git rev-parse --verify -q "origin/${GIT_REF}^{commit}")"; then :; else
  commit="$(git rev-parse --verify "${GIT_REF}^{commit}")"
fi
git checkout -q --detach "$commit"
echo "checked out $commit"

echo "== host settings ($HOST_DIR)"
mkdir -p "$HOST_DIR/nim-cache" "$HOST_DIR/outputs"
# The NIM runs as UID/GID 1000; on the DLAMI that is this user already.
[ "$(id -u)" = 1000 ] || chmod -R a+rwX "$HOST_DIR/nim-cache"
umask 077
cat > "$HOST_DIR/host.env" <<EOF
AWS_REGION=$AWS_REGION
NGC_KEY_PARAM=$NGC_KEY_PARAM
NIM_CACHE_DIR=$HOST_DIR/nim-cache
MVP2_OUTPUT_DIR=$HOST_DIR/outputs
EOF
umask 022

echo "== NIM image"
# shellcheck disable=SC1091
. cosmos_mvp/ops/nim.conf
if ! docker image inspect "$NIM_IMAGE" > /dev/null 2>&1; then
  key="$(aws ssm get-parameter --region "$AWS_REGION" --name "$NGC_KEY_PARAM" --with-decryption \
         --query Parameter.Value --output text 2>/dev/null)" \
    || { echo "error: cannot read $NGC_KEY_PARAM; store the key first (recog-aws.sh ngc-key)" >&2; exit 1; }
  printf '%s' "$key" | docker login nvcr.io --username '$oauthtoken' --password-stdin > /dev/null
  key=""
  start=$(date +%s)
  rc=0; docker pull -q "$NIM_IMAGE" > /dev/null || rc=$?
  docker logout nvcr.io > /dev/null 2>&1 || true   # no registry credential stays on disk
  [ "$rc" = 0 ] || { echo "error: docker pull $NIM_IMAGE failed" >&2; exit 1; }
  echo "pulled in $(( $(date +%s) - start ))s"
fi
digest="$(docker image inspect -f '{{index .RepoDigests 0}}' "$NIM_IMAGE")"
size="$(docker image inspect -f '{{.Size}}' "$NIM_IMAGE")"
echo "NIM image: $NIM_IMAGE  $digest  $(( size / 1000000 )) MB"
if [ -n "${NIM_IMAGE_DIGEST:-}" ] && [ "${digest#*@}" != "$NIM_IMAGE_DIGEST" ]; then
  echo "error: $NIM_IMAGE is ${digest#*@}, nim.conf pins $NIM_IMAGE_DIGEST" >&2; exit 1
fi

echo "== app image"
if [ -f cosmos_mvp/ops/Dockerfile ]; then
  start=$(date +%s)
  GIT_COMMIT="$commit" APP_UID="$(id -u)" APP_GID="$(id -g)" NIM_CACHE_DIR=x MVP2_OUTPUT_DIR=x \
    NIM_IMAGE="$NIM_IMAGE" NIM_MODEL_TYPE=x NIM_MODEL_VARIANT=x \
    docker compose -f cosmos_mvp/ops/compose.yml build -q app < /dev/null > "$HOME/build-mvp2.log" 2>&1 \
    || { tail -40 "$HOME/build-mvp2.log"; exit 1; }
  echo "built recog-mvp2-app:$commit in $(( $(date +%s) - start ))s"
else
  echo "no cosmos_mvp/ops/Dockerfile at this commit: NIM only"
fi

echo "== boot-time units"
sudo env AUTO_STOP_AT="${AUTO_STOP_AT:-22:00}" AUTO_STOP_TZ="${AUTO_STOP_TZ:-Asia/Tokyo}" \
  AUTO_STOP_LATE_HOURS="${AUTO_STOP_LATE_HOURS:-2}" bash scripts/ec2/autostop.sh --install
sudo tee /etc/systemd/system/recog-mvp2.service > /dev/null <<UNIT
[Unit]
Description=recog-mock MVP2 stack (cosmos_mvp/ops/ec2/stack.sh up)
Requires=docker.service
After=docker.service network-online.target recog-autostop.service
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
User=$(id -un)
ExecStart=$APP_DIR/cosmos_mvp/ops/ec2/stack.sh up
TimeoutStartSec=900

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable recog-mvp2.service > /dev/null 2>&1

echo "== start"
"$APP_DIR/cosmos_mvp/ops/ec2/stack.sh" up
