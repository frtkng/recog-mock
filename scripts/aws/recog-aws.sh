#!/usr/bin/env bash
# recog-mock on AWS: create, deploy, reach, stop and delete a single-instance GPU
# verification environment with the AWS CLI. PoC scope -- no IaC. Every resource
# is tagged Project=$STACK and recorded in a local state file, and `down` removes
# only what `up` created.
#
# Configuration : deploy/aws.env      (git-ignored; template: docs/aws.env.example)
# State         : deploy/state/$STACK.env (git-ignored; ids of the created resources)
# Prerequisites : bash, AWS CLI v2 (already authenticated), python3,
#                 Session Manager plugin (only for `tunnel`)
#
# usage: scripts/aws/recog-aws.sh <command> [args]
#
#   check               read-only: identity, quota, AMI, subnet, plugin, state
#   up --yes            create IAM role + instance profile and an inbound-closed
#                       security group (unless EXISTING_* are set), launch the
#                       instance, wait until SSM is online
#   deploy [GIT_REF]    clone/checkout GIT_REF (default: local HEAD SHA) on the
#                       instance, build the image, start the app (scripts/ec2/setup.sh)
#   smoke               sample inputs + GPU smoke test + in-image unit tests
#   app up|down|restart|status|logs [N]
#   run FILE | run -c 'CMD'   run a shell script on the instance as $APP_USER
#   tunnel [--windows]  forward localhost:$LOCAL_PORT -> instance 127.0.0.1:$REMOTE_PORT (default 7860)
#                       --windows: run the Windows session-manager-plugin.exe
#                       ($WIN_SSM_PLUGIN) so the listener is on Windows' localhost
#   status              instance state and app health
#   stop | start        stop / start the instance (start also starts the app)
#   down --yes          terminate the instance, delete what `up` created, verify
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
: "${AUTO_STOP_MINUTES:=360}"
: "${APP_USER:=ubuntu}"
: "${REPO_URL:=https://github.com/frtkng/recog-mock.git}"
: "${LOCAL_PORT:=7860}"
: "${REMOTE_PORT:=7860}"
: "${WIN_SSM_PLUGIN:=}"
export AWS_REGION AWS_PAGER=""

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
instance_id() { local id; id="$(state_get INSTANCE_ID)"; [ -n "$id" ] || die "no instance in $STATE (run: up --yes)"; echo "$id"; }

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
  log "plugin   : $(command -v session-manager-plugin || echo 'not on PATH (needed for tunnel)')"
  [ -z "$WIN_SSM_PLUGIN" ] || log "win plugin: $WIN_SSM_PLUGIN $([ -f "$WIN_SSM_PLUGIN" ] && echo present || echo MISSING)"
  if [ -f "$STATE" ]; then log "state    : $STATE"; sed 's/^/           /' "$STATE" >&2; else log "state    : none"; fi
}

cmd_up() {
  need_yes "${1:-}"
  [ -z "$(state_get INSTANCE_ID)" ] || die "instance already recorded in $STATE; run down --yes first"
  local ami subnet vpc sg profile userdata iid
  ami="$(resolve_ami)"; subnet="$(resolve_subnet)"
  vpc="$(aws_ ec2 describe-subnets --subnet-ids "$subnet" --query 'Subnets[0].VpcId' --output text)"

  if [ -n "$EXISTING_INSTANCE_PROFILE" ]; then
    profile="$EXISTING_INSTANCE_PROFILE"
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
  printf '#!/bin/bash\n# cost guard: power off after %s minutes\nshutdown -h +%s "%s time limit"\n' \
    "$AUTO_STOP_MINUTES" "$AUTO_STOP_MINUTES" "$STACK" > "$userdata"
  log "launching $INSTANCE_TYPE from $ami in $subnet (auto-stop after $AUTO_STOP_MINUTES min)"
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
  ssm_exec "export REPO_URL='$REPO_URL' GIT_REF='$ref'
$(cat "$ROOT/scripts/ec2/setup.sh")" 3600
}

cmd_smoke() { ssm_exec "cd ~/recog-mock && scripts/ec2/smoke.sh" 3600; }
cmd_app()   { ssm_exec "cd ~/recog-mock && scripts/ec2/app.sh $*" 900; }

cmd_run() {
  if [ "${1:-}" = "-c" ]; then ssm_exec "$2" "${3:-3600}"
  else [ -f "${1:-}" ] || die "usage: run FILE | run -c 'CMD'"; ssm_exec "$(cat "$1")" "${2:-3600}"; fi
}

cmd_tunnel() {
  local iid bindir=""; iid="$(instance_id)"
  if [ "${1:-}" = "--windows" ]; then
    [ -f "$WIN_SSM_PLUGIN" ] || die "set WIN_SSM_PLUGIN to the WSL path of session-manager-plugin.exe"
    bindir="$(mktemp -d)"
    # The CLI hands the session token to the plugin in AWS_SSM_START_SESSION_RESPONSE;
    # WSLENV forwards that variable to the Windows process. Nothing is written to disk.
    cat > "$bindir/session-manager-plugin" <<EOF
#!/bin/sh
export WSLENV="AWS_SSM_START_SESSION_RESPONSE\${WSLENV:+:\$WSLENV}"
exec "$WIN_SSM_PLUGIN" "\$@"
EOF
    chmod +x "$bindir/session-manager-plugin"
    PATH="$bindir:$PATH"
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
  [ -z "$bindir" ] || rm -rf "$bindir"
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
  log "note: the auto-stop timer only runs at first boot; stop the instance when done"
  cmd_app up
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
    aws iam detach-role-policy --role-name "$role" --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore 2>/dev/null || true
    aws_ iam delete-role --role-name "$role" && state_set ROLE_CREATED ""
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
  status) cmd_status ;;
  stop)   cmd_stop ;;
  start)  cmd_start ;;
  down)   cmd_down "$@" ;;
  *) sed -n '2,32p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
