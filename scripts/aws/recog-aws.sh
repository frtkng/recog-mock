#!/usr/bin/env bash
# recog-mock on AWS: create, deploy, reach, stop and delete a single-instance GPU
# verification environment with the AWS CLI. PoC scope -- no IaC. Every resource
# is tagged Project=$STACK and recorded in a local state file, and `down` removes
# only what `up` created.
#
# Configuration : deploy/aws.env      (git-ignored; template: docs/aws.env.example)
# State         : deploy/state/$STACK.env (git-ignored; ids of the created resources).
#                 Without it (another user's PC) the instance is found by its tag.
# Prerequisites : bash, AWS CLI v2 (already authenticated), python3,
#                 Session Manager plugin (for connect / tunnel and remote commands)
#
# Operating rule: anyone with the user permissions starts the instance with
# `connect`; it powers itself off at AUTO_STOP_AT (default 22:00 Asia/Tokyo; a
# boot after 21:30 or before 06:00 gets AUTO_STOP_LATE_HOURS instead).
#
# usage: scripts/aws/recog-aws.sh <command> [args]
#
#   connect [--windows|--linux]
#                       for users: start the instance if it is stopped, forward
#                       localhost:$LOCAL_PORT to the app, wait until it answers,
#                       keep the tunnel open until Ctrl+C. Default plugin: the
#                       Windows one when $WIN_SSM_PLUGIN exists (fast under WSL)
#   check               read-only: identity, quota, AMI, subnet, plugin, auto-stop, state
#   up --yes            create IAM role + instance profile and an inbound-closed
#                       security group (unless EXISTING_* are set), launch the
#                       instance with the auto-stop unit, wait until SSM is online
#   deploy [GIT_REF]    clone/checkout GIT_REF (default: local HEAD SHA) on the
#                       instance, build the image, install the boot-time units,
#                       start the app (scripts/ec2/setup.sh)
#   smoke               sample inputs + GPU smoke test + in-image unit tests
#   app up|wait|down|restart|status|logs [N]
#   run FILE | run -c 'CMD'   run a shell script on the instance as $APP_USER
#   tunnel [--windows]  forward localhost:$LOCAL_PORT -> instance 127.0.0.1:$REMOTE_PORT
#                       (no start, no readiness check; see connect)
#   status              instance state, app health, scheduled auto-stop
#   stop | start        stop / start the instance (start waits for the app)
#   down --yes          terminate the instance, delete what `up` created, verify
#   userdata            print the first-boot user-data that `up` would send
#   ngc-key             (MVP2) read the NGC API key without echo and store it as the
#                       SecureString parameter $NGC_KEY_PARAM; run it yourself in
#                       an interactive terminal -- the key never appears on screen,
#                       in arguments or in logs. `down` deletes the parameter
#
# Other deployments (MVP2: Cosmos 3 Nano Reasoner, see docs/mvp2/) reuse this
# script through their own env file (RECOG_AWS_ENV=deploy/aws-mvp2.env) and the
# HOST_*_SCRIPT / NGC_KEY_PARAM settings; the defaults are the MVP1 behaviour.
#
# The script never reads or prints credentials. 12-digit numbers in AWS output
# are masked.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ENV_FILE="${RECOG_AWS_ENV:-$ROOT/deploy/aws.env}"
# shellcheck disable=SC1090
if [ -f "$ENV_FILE" ]; then set -a; . "$ENV_FILE"; set +a; fi

: "${STACK:=recog-mock}"
: "${AWS_REGION:?set AWS_REGION (deploy/aws.env)}"
: "${INSTANCE_TYPE:=g4dn.xlarge}"
: "${AMI_ID:=}"
: "${AMI_SSM_PARAMETER:=/aws/service/deeplearning/ami/x86_64/base-oss-nvidia-driver-gpu-ubuntu-22.04/latest/ami-id}"
: "${ROOT_DEVICE_NAME:=/dev/sda1}"
: "${ROOT_VOLUME_GB:=100}"
: "${SUBNET_ID:=}"
: "${ASSOCIATE_PUBLIC_IP:=true}"
: "${EXISTING_SECURITY_GROUP_ID:=}"
: "${EXISTING_INSTANCE_PROFILE:=}"
: "${AUTO_STOP_AT:=22:00}"
: "${AUTO_STOP_TZ:=Asia/Tokyo}"
: "${AUTO_STOP_LATE_HOURS:=2}"
# Host-side scripts (repository-relative) for deploy / app / smoke. Defaults: MVP1.
: "${HOST_SETUP_SCRIPT:=scripts/ec2/setup.sh}"
: "${HOST_APP_SCRIPT:=scripts/ec2/app.sh}"
: "${HOST_SMOKE_SCRIPT:=scripts/ec2/smoke.sh}"
# SSM SecureString parameter with the NGC API key (MVP2 only; empty = not used).
# `up` lets the instance role read exactly this parameter.
: "${NGC_KEY_PARAM:=}"
: "${APP_USER:=ubuntu}"
: "${REPO_URL:=https://github.com/frtkng/recog-mock.git}"
: "${LOCAL_PORT:=7860}"
: "${REMOTE_PORT:=7860}"
: "${WIN_SSM_PLUGIN:=}"
: "${WIN_CURL:=/mnt/c/Windows/System32/curl.exe}"
: "${CONNECT_TIMEOUT_SEC:=900}"
: "${CONNECT_LOST_SEC:=60}"
export AWS_REGION AWS_PAGER=""
[ -z "${AUTO_STOP_MINUTES:-}" ] || echo "warning: AUTO_STOP_MINUTES is obsolete; see AUTO_STOP_AT in docs/aws.env.example" >&2

STATE_DIR="$ROOT/deploy/state"
STATE="$STATE_DIR/$STACK.env"
ROLE_NAME="${STACK}-ssm"
SG_NAME="${STACK}-sg"
TAGS="{Key=Project,Value=$STACK},{Key=Name,Value=$STACK}"

log()  { printf '%s\n' "$*" >&2; }
die()  { log "error: $*"; exit 1; }
# Mask standalone 12-digit numbers (account ids); digits inside longer tokens such as
# commit SHAs are left alone.
mask() { sed -E 's/(^|[^0-9A-Za-z])[0-9]{12}([^0-9A-Za-z]|$)/\1************\2/g'; }
aws_() { aws "$@" 2> >(mask >&2); }

state_get() { [ -f "$STATE" ] && sed -n "s/^$1=//p" "$STATE" | tail -1 || true; }
state_set() {
  mkdir -p "$STATE_DIR"; touch "$STATE"
  grep -v "^$1=" "$STATE" > "$STATE.tmp" || true
  printf '%s=%s\n' "$1" "$2" >> "$STATE.tmp"; mv "$STATE.tmp" "$STATE"
}
need_yes() { [ "${1:-}" = "--yes" ] || die "this command creates or deletes AWS resources; re-run with --yes"; }
# The recorded instance, else the single live instance tagged Project=$STACK
# (users other than the one who ran `up` have no state file).
instance_id() {
  local id; id="$(state_get INSTANCE_ID)"
  if [ -z "$id" ]; then
    id="$(aws_ ec2 describe-instances --filters "Name=tag:Project,Values=$STACK" \
          "Name=instance-state-name,Values=pending,running,stopping,stopped" \
          --query 'Reservations[].Instances[].InstanceId' --output text)"
    case "$(wc -w <<< "$id")" in
      1) ;;
      0) die "no instance tagged Project=$STACK in $AWS_REGION (admin: up --yes)" ;;
      *) die "several instances tagged Project=$STACK; record the right one in $STATE (INSTANCE_ID=...)" ;;
    esac
  fi
  echo "$id"
}

# ------------------------------------------------------------------ remote exec
# ssm_exec SCRIPT_TEXT [TIMEOUT_SEC] -- run as $APP_USER, stream output, return its exit code
#
# Uses a Session Manager session (document AWS-StartInteractiveCommand), the same
# channel as the port forward, rather than Run Command: during verification Run
# Command returned AccessDenied for every document on a freshly launched instance
# while sessions worked (docs/deploy_ec2.md section 10). Needs the plugin and
# util-linux `script` (a pseudo-terminal for the plugin). The script travels
# base64-encoded inside the session parameters and is deleted after it runs.
ssm_exec() {
  local iid text timeout b64 pf out rc
  iid="$(instance_id)"; text="$1"; timeout="${2:-3600}"
  command -v session-manager-plugin > /dev/null || die "session-manager-plugin not on PATH (needed for remote commands)"
  b64="$(printf 'export COMPOSE_ANSI=never COMPOSE_PROGRESS=plain TERM=dumb\n%s\n' "$text" | base64 -w0)"
  [ "${#b64}" -le 16000 ] || die "remote script too long for a session parameter (${#b64} bytes base64)"
  pf="$(mktemp)"; out="$(mktemp)"
  python3 -I -c 'import json,sys; print(json.dumps({"command": [sys.argv[1]]}))' \
    "f=\$(mktemp); echo $b64 | base64 -d > \$f; chmod 644 \$f; sudo -u $APP_USER -H timeout $timeout bash \$f < /dev/null; rc=\$?; rm -f \$f; echo __RECOG_RC__=\$rc" > "$pf"
  script -qec "aws ssm start-session --target $iid --document-name AWS-StartInteractiveCommand --parameters file://$pf" \
    /dev/null < /dev/null 2>&1 | tr -d '\r' | sed -E 's/^(\^@)+//' | mask | tee "$out" | grep -v '^__RECOG_RC__=' || true
  rm -f "$pf"
  rc="$(sed -n 's/^__RECOG_RC__=//p' "$out" | tail -1)"; rm -f "$out"
  [ -n "$rc" ] || { log "remote: no exit status received (session failed?)"; return 1; }
  [ "$rc" = 0 ] || log "remote: exit $rc"
  return "$rc"
}

# ------------------------------------------------------------------ helpers
resolve_ami() {
  if [ -n "$AMI_ID" ]; then echo "$AMI_ID"; return; fi
  aws_ ssm get-parameter --name "$AMI_SSM_PARAMETER" --query Parameter.Value --output text
}

# Validate the auto-stop settings locally and show what they mean right now.
autostop_preview() {
  AUTO_STOP_AT="$AUTO_STOP_AT" AUTO_STOP_TZ="$AUTO_STOP_TZ" AUTO_STOP_LATE_HOURS="$AUTO_STOP_LATE_HOURS" \
    bash "$ROOT/scripts/ec2/autostop.sh" --dry-run 2>&1
}

# First-boot user-data: install scripts/ec2/autostop.sh as the boot-time unit and arm
# it, so the cost guard exists before the first deploy (setup.sh re-installs the same
# script from the repository on every deploy).
userdata() {
  local b64; b64="$(base64 -w0 "$ROOT/scripts/ec2/autostop.sh")"
  cat <<EOF
#!/bin/bash
# $STACK cost guard (scripts/aws/recog-aws.sh userdata)
f=\$(mktemp)
echo '$b64' | base64 -d > "\$f"
AUTO_STOP_AT='$AUTO_STOP_AT' AUTO_STOP_TZ='$AUTO_STOP_TZ' AUTO_STOP_LATE_HOURS='$AUTO_STOP_LATE_HOURS' bash "\$f" --install
rm -f "\$f"
EOF
}

# Run the Windows session-manager-plugin.exe from WSL: its listener is on Windows'
# localhost, which avoids the slow WSL2 NAT path (docs/deploy_ec2.md section 7).
use_windows_plugin() {
  [ -n "$WIN_SSM_PLUGIN" ] && [ -f "$WIN_SSM_PLUGIN" ] \
    || die "set WIN_SSM_PLUGIN to the WSL path of session-manager-plugin.exe"
  PLUGIN_BINDIR="$(mktemp -d)"
  # The CLI hands the session token to the plugin in AWS_SSM_START_SESSION_RESPONSE;
  # WSLENV forwards that variable to the Windows process. Nothing is written to disk.
  cat > "$PLUGIN_BINDIR/session-manager-plugin" <<EOF
#!/bin/sh
export WSLENV="AWS_SSM_START_SESSION_RESPONSE\${WSLENV:+:\$WSLENV}"
exec "$WIN_SSM_PLUGIN" "\$@"
EOF
  chmod +x "$PLUGIN_BINDIR/session-manager-plugin"
  PATH="$PLUGIN_BINDIR:$PATH"
}

resolve_subnet() {
  if [ -n "$SUBNET_ID" ]; then echo "$SUBNET_ID"; return; fi
  local azs az sn
  azs="$(aws_ ec2 describe-instance-type-offerings --location-type availability-zone \
        --filters "Name=instance-type,Values=$INSTANCE_TYPE" --query 'InstanceTypeOfferings[].Location' --output text)"
  for az in $(tr '\t' '\n' <<< "$azs" | sort); do
    sn="$(aws_ ec2 describe-subnets --filters Name=default-for-az,Values=true "Name=availability-zone,Values=$az" \
          --query 'Subnets[0].SubnetId' --output text)"
    if [ -n "$sn" ] && [ "$sn" != None ]; then echo "$sn"; return; fi
  done
  die "no default subnet in an AZ offering $INSTANCE_TYPE; set SUBNET_ID"
}

# ------------------------------------------------------------------ commands
cmd_check() {
  log "identity : $(aws_ sts get-caller-identity --query Arn --output text | mask)"
  log "region   : $AWS_REGION   stack: $STACK   type: $INSTANCE_TYPE"
  log "G quota  : $(aws_ service-quotas get-service-quota --service-code ec2 --quota-code L-DB2E81BA \
                    --query Quota.Value --output text) vCPU (on-demand G and VT)"
  local ami; ami="$(resolve_ami)"
  log "AMI      : $ami ($(aws_ ec2 describe-images --image-ids "$ami" --query 'Images[0].[Name,State]' --output text))"
  log "subnet   : $(resolve_subnet)"
  log "SG       : ${EXISTING_SECURITY_GROUP_ID:-<create $SG_NAME, no inbound>}"
  log "profile  : ${EXISTING_INSTANCE_PROFILE:-<create $ROLE_NAME, AmazonSSMManagedInstanceCore only>}"
  if [ -n "$NGC_KEY_PARAM" ]; then
    log "NGC key  : $NGC_KEY_PARAM ($(aws_ ssm describe-parameters --parameter-filters "Key=Name,Values=$NGC_KEY_PARAM" \
                    --query 'length(Parameters)' --output text | sed 's/^0$/not stored yet: run ngc-key/; s/^1$/stored/'))"
  fi
  log "host     : setup=$HOST_SETUP_SCRIPT app=$HOST_APP_SCRIPT smoke=$HOST_SMOKE_SCRIPT"
  log "plugin   : $(command -v session-manager-plugin || echo 'not on PATH (needed for tunnel)')"
  [ -z "$WIN_SSM_PLUGIN" ] || log "win plugin: $WIN_SSM_PLUGIN $([ -f "$WIN_SSM_PLUGIN" ] && echo present || echo MISSING)"
  log "auto-stop: $AUTO_STOP_AT $AUTO_STOP_TZ (late boot: +$AUTO_STOP_LATE_HOURS h) -> if booted now, $(autostop_preview | sed 's/^auto-stop: //')"
  if [ -f "$STATE" ]; then log "state    : $STATE"; sed 's/^/           /' "$STATE" >&2; else log "state    : none"; fi
}

cmd_up() {
  need_yes "${1:-}"
  [ -z "$(state_get INSTANCE_ID)" ] || die "instance already recorded in $STATE; run down --yes first"
  autostop_preview > /dev/null || die "invalid auto-stop settings: $(autostop_preview | grep '^error' | head -1)"
  local ami subnet vpc sg profile userdata iid
  ami="$(resolve_ami)"; subnet="$(resolve_subnet)"
  vpc="$(aws_ ec2 describe-subnets --subnet-ids "$subnet" --query 'Subnets[0].VpcId' --output text)"

  if [ -n "$EXISTING_INSTANCE_PROFILE" ]; then
    profile="$EXISTING_INSTANCE_PROFILE"
    [ -z "$NGC_KEY_PARAM" ] || log "note: $profile must allow ssm:GetParameter on $NGC_KEY_PARAM"
  else
    profile="$ROLE_NAME"
    log "creating IAM role + instance profile $profile (AmazonSSMManagedInstanceCore)"
    aws_ iam create-role --role-name "$ROLE_NAME" --description "$STACK: SSM only" \
      --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}' \
      --tags "Key=Project,Value=$STACK" > /dev/null
    state_set ROLE_CREATED "$ROLE_NAME"
    aws_ iam attach-role-policy --role-name "$ROLE_NAME" --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
    aws_ iam create-instance-profile --instance-profile-name "$profile" --tags "Key=Project,Value=$STACK" > /dev/null
    state_set PROFILE_CREATED "$profile"
    aws_ iam add-role-to-instance-profile --instance-profile-name "$profile" --role-name "$ROLE_NAME"
    if [ -n "$NGC_KEY_PARAM" ]; then
      log "allowing the role to read $NGC_KEY_PARAM (ssm:GetParameter on that parameter only)"
      aws_ iam put-role-policy --role-name "$ROLE_NAME" --policy-name ngc-key-read --policy-document \
        "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"ssm:GetParameter\",\"Resource\":\"arn:aws:ssm:$AWS_REGION:*:parameter$NGC_KEY_PARAM\"}]}"
    fi
    sleep 10   # instance profiles take a few seconds to become usable by EC2
  fi

  if [ -n "$EXISTING_SECURITY_GROUP_ID" ]; then
    sg="$EXISTING_SECURITY_GROUP_ID"
  else
    log "creating security group $SG_NAME in $vpc (no inbound rules)"
    sg="$(aws_ ec2 create-security-group --group-name "$SG_NAME" --vpc-id "$vpc" \
          --description "$STACK: no inbound, egress only" \
          --tag-specifications "ResourceType=security-group,Tags=[$TAGS]" --query GroupId --output text)"
    state_set SG_CREATED "$sg"
  fi

  local pubip=--associate-public-ip-address
  [ "$ASSOCIATE_PUBLIC_IP" = true ] || pubip=--no-associate-public-ip-address
  userdata="$(mktemp)"
  userdata > "$userdata"
  log "launching $INSTANCE_TYPE from $ami in $subnet ($(autostop_preview))"
  local tries=0
  until iid="$(aws_ ec2 run-instances --image-id "$ami" --instance-type "$INSTANCE_TYPE" --count 1 \
        --subnet-id "$subnet" --security-group-ids "$sg" \
        "$pubip" \
        --iam-instance-profile "Name=$profile" \
        --metadata-options HttpTokens=required,HttpEndpoint=enabled,HttpPutResponseHopLimit=2 \
        --block-device-mappings "[{\"DeviceName\":\"$ROOT_DEVICE_NAME\",\"Ebs\":{\"VolumeSize\":$ROOT_VOLUME_GB,\"VolumeType\":\"gp3\",\"Encrypted\":true,\"DeleteOnTermination\":true}}]" \
        --instance-initiated-shutdown-behavior stop \
        --user-data "file://$userdata" \
        --tag-specifications "ResourceType=instance,Tags=[$TAGS]" "ResourceType=volume,Tags=[$TAGS]" \
                             "ResourceType=network-interface,Tags=[$TAGS]" \
        --query 'Instances[0].InstanceId' --output text)"; do
    tries=$((tries + 1)); [ "$tries" -lt 3 ] || die "run-instances failed"
    log "retrying run-instances (instance profile propagation)"; sleep 15
  done
  rm -f "$userdata"
  state_set INSTANCE_ID "$iid"; state_set AMI_ID "$ami"; state_set SUBNET_ID "$subnet"
  log "instance $iid: waiting for running + SSM online"
  aws_ ec2 wait instance-running --instance-ids "$iid"
  wait_ssm "$iid"
  log "up: $iid ready. next: $0 deploy"
}

wait_ssm() {
  local iid="$1" ping
  for _ in $(seq 1 60); do
    ping="$(aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$iid" \
            --query 'InstanceInformationList[0].PingStatus' --output text 2>/dev/null || true)"
    [ "$ping" = Online ] && return 0
    sleep 10
  done
  die "SSM agent on $iid did not come online"
}

cmd_deploy() {
  local ref="${1:-$(git -C "$ROOT" rev-parse HEAD)}"
  if [ -z "${1:-}" ] && [ -z "$(git -C "$ROOT" branch -r --contains HEAD 2>/dev/null)" ]; then
    die "local HEAD $ref is not on any remote branch; push it first (the instance clones $REPO_URL)"
  fi
  log "deploy $ref from $REPO_URL"
  [ -f "$ROOT/$HOST_SETUP_SCRIPT" ] || die "no host setup script $HOST_SETUP_SCRIPT"
  ssm_exec "export REPO_URL='$REPO_URL' GIT_REF='$ref'
export AUTO_STOP_AT='$AUTO_STOP_AT' AUTO_STOP_TZ='$AUTO_STOP_TZ' AUTO_STOP_LATE_HOURS='$AUTO_STOP_LATE_HOURS'
export AWS_REGION='$AWS_REGION' NGC_KEY_PARAM='$NGC_KEY_PARAM'
$(cat "$ROOT/$HOST_SETUP_SCRIPT")" 3600
}

cmd_smoke() { ssm_exec "cd ~/recog-mock && $HOST_SMOKE_SCRIPT" 3600; }
cmd_app()   { ssm_exec "cd ~/recog-mock && $HOST_APP_SCRIPT $*" 900; }

# Store the NGC API key without it ever being echoed, passed as an argument
# (visible in the process list) or written anywhere but a 0600 temp file that is
# removed right away. CloudTrail records PutParameter without SecureString values.
cmd_ngc_key() {
  [ -n "$NGC_KEY_PARAM" ] || die "set NGC_KEY_PARAM in $ENV_FILE"
  [ -t 0 ] || die "run ngc-key yourself in an interactive terminal (the key is read without echo)"
  local key f
  read -rsp "NGC API key for $NGC_KEY_PARAM (input hidden): " key; echo >&2
  [ -n "$key" ] || die "empty key; nothing stored"
  f="$(mktemp)"; chmod 600 "$f"
  printf '%s' "$key" > "$f"; key=""
  if ! aws_ ssm put-parameter --name "$NGC_KEY_PARAM" --type SecureString --overwrite \
        --description "$STACK: NGC API key (nvcr.io pull and NIM model download)" \
        --value "file://$f" > /dev/null; then
    rm -f "$f"; die "could not store the key"
  fi
  rm -f "$f"
  aws_ ssm add-tags-to-resource --resource-type Parameter --resource-id "$NGC_KEY_PARAM" \
    --tags "Key=Project,Value=$STACK" > /dev/null || true
  state_set NGC_PARAM_CREATED "$NGC_KEY_PARAM"
  log "stored $NGC_KEY_PARAM (SecureString). The value is never printed; down --yes deletes it."
}

cmd_run() {
  if [ "${1:-}" = "-c" ]; then ssm_exec "$2" "${3:-3600}"
  else [ -f "${1:-}" ] || die "usage: run FILE | run -c 'CMD'"; ssm_exec "$(cat "$1")" "${2:-3600}"; fi
}

cmd_tunnel() {
  local iid; iid="$(instance_id)"; PLUGIN_BINDIR=""
  if [ "${1:-}" = "--windows" ]; then
    use_windows_plugin
    log "Windows plugin: the listener is on Windows' localhost:$LOCAL_PORT"
  fi
  command -v session-manager-plugin > /dev/null || die "session-manager-plugin not on PATH"
  local reason; reason="$STACK tunnel $LOCAL_PORT-$REMOTE_PORT $$-$(date +%s)"
  log "forwarding localhost:$LOCAL_PORT -> $iid 127.0.0.1:$REMOTE_PORT (Ctrl+C to stop)"
  aws_ ssm start-session --target "$iid" --document-name AWS-StartPortForwardingSession --reason "$reason" \
    --parameters "{\"portNumber\":[\"$REMOTE_PORT\"],\"localPortNumber\":[\"$LOCAL_PORT\"]}" || true
  # The Linux plugin ends its own session; the Windows one has no credentials to do so.
  # Close only the session this invocation opened (matched by its reason).
  for s in $(aws ssm describe-sessions --state Active --filters "key=Target,value=$iid" \
             --query "Sessions[?Reason=='$reason'].SessionId" --output text 2>/dev/null); do
    aws ssm terminate-session --session-id "$s" > /dev/null 2>&1 || true
  done
  [ -z "$PLUGIN_BINDIR" ] || rm -rf "$PLUGIN_BINDIR"
}

# ------------------------------------------------------------------ connect
# The user-facing entry point. Uses only ec2:DescribeInstances, ec2:StartInstances,
# ssm:StartSession (AWS-StartPortForwardingSession) and ssm:TerminateSession for the
# caller's own session -- no remote commands (docs/deploy_ec2.md section 3). Readiness
# is checked through the tunnel itself, so it also covers the SSM agent coming online
# and recog-app.service starting the container after a boot.

# HTTP status of GET / on the local end of the tunnel ("000": nothing answers).
probe_local() {
  if [ "$CONNECT_MODE" = windows ]; then
    "$WIN_CURL" -s -o NUL -w '%{http_code}' --noproxy '*' --max-time 5 "http://127.0.0.1:$LOCAL_PORT/" 2>/dev/null || true
  else
    python3 -I - "$LOCAL_PORT" <<'PY'
import sys, urllib.error, urllib.request
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never via a proxy
try:
    print(opener.open(f"http://127.0.0.1:{sys.argv[1]}/", timeout=5).status)
except urllib.error.HTTPError as exc:
    print(exc.code)
except Exception:
    print("000")
PY
  fi
}

# Globals, because the EXIT trap runs after cmd_connect's locals are gone.
C_PID=""; C_SID=""; C_OUT=""
connect_cleanup() {
  trap - INT TERM EXIT
  if [ -n "$C_PID" ] && kill -0 "$C_PID" 2>/dev/null; then
    pkill -TERM -P "$C_PID" 2>/dev/null || true; kill "$C_PID" 2>/dev/null || true
  fi
  # The Windows plugin cannot end its own session; close the one this run opened.
  [ -z "$C_SID" ] || aws ssm terminate-session --session-id "$C_SID" > /dev/null 2>&1 || true
  [ -z "$C_OUT" ] || rm -f "$C_OUT"
  [ -z "$PLUGIN_BINDIR" ] || rm -rf "$PLUGIN_BINDIR"
}

cmd_connect() {
  CONNECT_MODE=auto; PLUGIN_BINDIR=""
  case "${1:-}" in
    --windows) CONNECT_MODE=windows ;;
    --linux) CONNECT_MODE=linux ;;
    "") ;;
    *) die "usage: connect [--windows|--linux]" ;;
  esac
  if [ "$CONNECT_MODE" = auto ]; then
    CONNECT_MODE=linux
    [ -n "$WIN_SSM_PLUGIN" ] && [ -f "$WIN_SSM_PLUGIN" ] && CONNECT_MODE=windows
  fi
  if [ "$CONNECT_MODE" = windows ]; then
    use_windows_plugin
    [ -x "$WIN_CURL" ] || die "Windows curl.exe not found at $WIN_CURL (set WIN_CURL)"
  fi
  command -v session-manager-plugin > /dev/null || die "session-manager-plugin not on PATH"

  local iid state t0 code reason deadline
  t0="$(date +%s)"
  [ "$(probe_local)" = 000 ] \
    || die "localhost:$LOCAL_PORT already answers (another tunnel or a local app); set LOCAL_PORT to a free port"
  iid="$(instance_id)"
  state="$(aws_ ec2 describe-instances --instance-ids "$iid" --query 'Reservations[0].Instances[0].State.Name' --output text)"
  case "$state" in
    running) log "instance is running" ;;
    pending) log "instance is starting" ;;
    stopped|stopping)
      if [ "$state" = stopping ]; then
        log "instance is stopping; it is started again once stopped"
        aws_ ec2 wait instance-stopped --instance-ids "$iid"
      fi
      log "starting the instance (billing starts now; it powers off by itself at the scheduled time)"
      aws_ ec2 start-instances --instance-ids "$iid" > /dev/null ;;
    *) die "instance is $state" ;;
  esac
  if [ "$state" != running ]; then
    aws_ ec2 wait instance-running --instance-ids "$iid"
    log "  instance running after $(( $(date +%s) - t0 ))s"
  fi

  reason="$STACK connect $LOCAL_PORT-$REMOTE_PORT $$-$t0"
  C_OUT="$(mktemp)"; deadline=$(( t0 + CONNECT_TIMEOUT_SEC ))
  trap 'connect_cleanup; log "disconnected"; exit 0' INT TERM
  trap connect_cleanup EXIT

  log "waiting for the session and the app (up to $(( CONNECT_TIMEOUT_SEC / 60 )) min) ..."
  while :; do
    if [ -z "$C_PID" ] || ! kill -0 "$C_PID" 2>/dev/null; then
      [ -z "$C_PID" ] || sleep 10   # the SSM agent is not online yet: retry
      aws ssm start-session --target "$iid" --document-name AWS-StartPortForwardingSession --reason "$reason" \
        --parameters "{\"portNumber\":[\"$REMOTE_PORT\"],\"localPortNumber\":[\"$LOCAL_PORT\"]}" \
        > "$C_OUT" 2>&1 < /dev/null &
      C_PID=$!
    fi
    sleep 5
    C_SID="$(sed -n 's/.*SessionId: *\([A-Za-z0-9._@-]*\).*/\1/p' "$C_OUT" | tail -1)"
    code="$(probe_local)"
    [ "$code" = 200 ] && break
    [ "$(date +%s)" -lt "$deadline" ] \
      || die "the app did not answer within $(( CONNECT_TIMEOUT_SEC / 60 )) min (last HTTP status $code); admin: $0 status"
  done
  log "ready after $(( $(date +%s) - t0 ))s: open http://localhost:$LOCAL_PORT/  (Ctrl+C to disconnect)"
  log "the page header shows when the instance powers itself off"
  # Stay while the app answers. A powered-off instance does not end the session
  # promptly (verification: still "Connected" 6 min after the auto-stop), so give
  # up after CONNECT_LOST_SEC without an answer; the EXIT trap closes the session.
  local fails=0
  while kill -0 "$C_PID" 2>/dev/null; do
    sleep 20 & wait $!
    if [ "$(probe_local)" = 200 ]; then fails=0; else fails=$((fails + 1)); fi
    if [ $(( fails * 20 )) -ge "$CONNECT_LOST_SEC" ]; then
      log "the app has not answered for ${CONNECT_LOST_SEC}s (powered off at the scheduled time?); closing the tunnel. Run connect again to start it."
      return 0
    fi
  done
  log "tunnel closed (the instance may have been stopped by the auto-stop); run connect again"
}

cmd_status() {
  local iid; iid="$(instance_id)"
  aws_ ec2 describe-instances --instance-ids "$iid" \
    --query 'Reservations[0].Instances[0].[InstanceId,InstanceType,State.Name,LaunchTime]' --output text
  if [ "$(aws ec2 describe-instances --instance-ids "$iid" --query 'Reservations[0].Instances[0].State.Name' --output text)" = running ]; then
    cmd_app status
  fi
}

cmd_stop() {
  local iid; iid="$(instance_id)"
  aws_ ec2 stop-instances --instance-ids "$iid" > /dev/null
  aws_ ec2 wait instance-stopped --instance-ids "$iid"
  log "stopped $iid (EBS is still billed while stopped)"
}

cmd_start() {
  local iid; iid="$(instance_id)"
  aws_ ec2 start-instances --instance-ids "$iid" > /dev/null
  aws_ ec2 wait instance-running --instance-ids "$iid"
  wait_ssm "$iid"
  cmd_app wait   # recog-app.service starts the container at boot
}

cmd_down() {
  need_yes "${1:-}"
  [ -f "$STATE" ] || die "no state file $STATE"
  local iid sg role profile left=0
  iid="$(state_get INSTANCE_ID)"; sg="$(state_get SG_CREATED)"
  role="$(state_get ROLE_CREATED)"; profile="$(state_get PROFILE_CREATED)"
  if [ -n "$iid" ]; then
    log "terminating $iid"
    aws_ ec2 terminate-instances --instance-ids "$iid" > /dev/null
    aws_ ec2 wait instance-terminated --instance-ids "$iid"
    state_set INSTANCE_ID ""
  fi
  if [ -n "$sg" ]; then
    log "deleting security group $sg"
    for _ in $(seq 1 18); do
      aws ec2 delete-security-group --group-id "$sg" > /dev/null 2>&1 && { state_set SG_CREATED ""; break; }
      sleep 10   # the ENI is released shortly after termination
    done
  fi
  if [ -n "$profile" ]; then
    log "deleting instance profile $profile"
    aws iam remove-role-from-instance-profile --instance-profile-name "$profile" --role-name "$ROLE_NAME" 2>/dev/null || true
    aws_ iam delete-instance-profile --instance-profile-name "$profile" && state_set PROFILE_CREATED ""
  fi
  if [ -n "$role" ]; then
    log "deleting IAM role $role"
    aws iam delete-role-policy --role-name "$role" --policy-name ngc-key-read 2>/dev/null || true
    aws iam detach-role-policy --role-name "$role" --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore 2>/dev/null || true
    aws_ iam delete-role --role-name "$role" && state_set ROLE_CREATED ""
  fi

  local param; param="$(state_get NGC_PARAM_CREATED)"
  if [ -n "$param" ]; then
    log "deleting parameter $param"
    aws_ ssm delete-parameter --name "$param" && state_set NGC_PARAM_CREATED ""
  fi

  log "verifying nothing tagged Project=$STACK is left"
  local n
  n="$(aws ec2 describe-instances --filters "Name=tag:Project,Values=$STACK" \
       "Name=instance-state-name,Values=pending,running,stopping,stopped,shutting-down" \
       --query 'length(Reservations[].Instances[])' --output text)"; log "  instances : $n"; left=$((left + n))
  n="$(aws ec2 describe-volumes --filters "Name=tag:Project,Values=$STACK" --query 'length(Volumes)' --output text)"
  log "  volumes   : $n"; left=$((left + n))
  n="$(aws ec2 describe-security-groups --filters "Name=tag:Project,Values=$STACK" --query 'length(SecurityGroups)' --output text)"
  log "  SGs       : $n"; left=$((left + n))
  if aws iam get-role --role-name "$ROLE_NAME" > /dev/null 2>&1 && [ -z "$EXISTING_INSTANCE_PROFILE" ]; then
    log "  IAM role  : still present"; left=$((left + 1)); else log "  IAM role  : none"; fi
  if [ -n "$NGC_KEY_PARAM" ]; then
    n="$(aws ssm describe-parameters --parameter-filters "Key=Name,Values=$NGC_KEY_PARAM" --query 'length(Parameters)' --output text)"
    log "  NGC param : $n"; left=$((left + n))
  fi
  if [ "$left" -eq 0 ]; then rm -f "$STATE"; log "down: nothing left"; else die "down: $left resource(s) remain"; fi
}

cmd="${1:-}"; shift || true
case "$cmd" in
  check)  cmd_check ;;
  up)     cmd_up "$@" ;;
  deploy) cmd_deploy "$@" ;;
  smoke)  cmd_smoke ;;
  app)    cmd_app "$@" ;;
  run)    cmd_run "$@" ;;
  tunnel) cmd_tunnel "$@" ;;
  connect) cmd_connect "$@" ;;
  status) cmd_status ;;
  stop)   cmd_stop ;;
  start)  cmd_start ;;
  down)   cmd_down "$@" ;;
  userdata) userdata ;;
  ngc-key) cmd_ngc_key ;;
  *) sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 2 ;;
esac
