#!/usr/bin/env bash
# Cost guard for the GPU host: schedule an OS power-off at a fixed local time,
# re-armed at EVERY boot by the systemd unit recog-autostop.service.
# EC2 turns an OS power-off into "stopped" (instance-initiated shutdown
# behavior = stop, set by scripts/aws/recog-aws.sh up), so disks and outputs stay.
#
# Rule (defaults):
#   boot between 06:00 and 21:30 Asia/Tokyo  -> power off at 22:00 the same day
#   boot from 21:30 to 06:00 (late / early)  -> power off 2 hours after boot
#
#   autostop.sh                          decide, write $STATE_DIR/stop_at, `shutdown -h +N`
#   autostop.sh --dry-run [--now EPOCH]  print the decision only (no root needed)
#   autostop.sh --install                as root: copy to /usr/local/sbin/recog-autostop,
#                                        write /etc/default/recog-autostop from the
#                                        current settings, enable the unit, arm it now
#
# Settings (environment; the unit reads /etc/default/recog-autostop):
#   AUTO_STOP_AT=22:00          HH:MM local time, or "off" to disable (cancels a pending stop)
#   AUTO_STOP_TZ=Asia/Tokyo     IANA zone; must exist under /usr/share/zoneinfo
#   AUTO_STOP_LATE_HOURS=2      hours after boot for a late / early boot (1-24)
#   AUTO_STOP_DAY_START=06:00   boots before this time count as early
#   AUTO_STOP_MIN_MINUTES=30    a boot closer than this to AUTO_STOP_AT counts as late
#
# An invalid setting never disables the guard: the host is then powered off
# AUTO_STOP_LATE_HOURS (or 2) hours after boot and the script exits 1.
set -uo pipefail

AT="${AUTO_STOP_AT:-22:00}"
TZNAME="${AUTO_STOP_TZ:-Asia/Tokyo}"
LATE="${AUTO_STOP_LATE_HOURS:-2}"
DAY_START="${AUTO_STOP_DAY_START:-06:00}"
MIN_MIN="${AUTO_STOP_MIN_MINUTES:-30}"
STATE_DIR="${AUTO_STOP_STATE_DIR:-/run/recog-autostop}"
ZONEINFO="${AUTO_STOP_ZONEINFO:-/usr/share/zoneinfo}"

dry=0; now=""; install=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) dry=1 ;;
    --now) now="$2"; shift ;;
    --install) install=1 ;;
    *) echo "usage: $0 [--dry-run [--now EPOCH] | --install]" >&2; exit 2 ;;
  esac
  shift
done

if [ "$install" = 1 ]; then
  [ "$(id -u)" = 0 ] || { echo "error: --install must run as root" >&2; exit 1; }
  install -m 755 "$0" /usr/local/sbin/recog-autostop
  cat > /etc/default/recog-autostop <<EOF
# recog-mock auto-stop settings (written by autostop.sh --install; see that script)
AUTO_STOP_AT=$AT
AUTO_STOP_TZ=$TZNAME
AUTO_STOP_LATE_HOURS=$LATE
AUTO_STOP_DAY_START=$DAY_START
AUTO_STOP_MIN_MINUTES=$MIN_MIN
EOF
  cat > /etc/systemd/system/recog-autostop.service <<'EOF'
[Unit]
Description=recog-mock cost guard: schedule the power-off for this boot
# `shutdown -h +N` schedules through logind over D-Bus.
After=systemd-logind.service dbus.service

[Service]
Type=oneshot
RemainAfterExit=yes
EnvironmentFile=-/etc/default/recog-autostop
ExecStart=/usr/local/sbin/recog-autostop

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable recog-autostop.service > /dev/null 2>&1
  # Arm it for the current boot as well (a re-run replaces the pending stop).
  systemctl restart recog-autostop.service; rc=$?
  journalctl -u recog-autostop.service -b --no-pager -o cat -n 20 2> /dev/null \
    | grep -E '^(auto-stop|error):' | tail -3
  exit "$rc"
fi

[ -n "$now" ] || now="$(date +%s)"
hhmm='^([01][0-9]|2[0-3]):[0-5][0-9]$'
errors=()

if [ "$AT" = off ]; then
  echo "auto-stop: disabled (AUTO_STOP_AT=off)"
  if [ "$dry" = 0 ]; then shutdown -c > /dev/null 2>&1 || true; rm -f "$STATE_DIR/stop_at"; fi
  exit 0
fi

[[ "$AT" =~ $hhmm ]] || errors+=("AUTO_STOP_AT='$AT' is not HH:MM")
[[ "$DAY_START" =~ $hhmm ]] || errors+=("AUTO_STOP_DAY_START='$DAY_START' is not HH:MM")
[ -f "$ZONEINFO/$TZNAME" ] || errors+=("AUTO_STOP_TZ='$TZNAME' not found under $ZONEINFO")
if ! [[ "$LATE" =~ ^[0-9]+$ ]] || [ "$LATE" -lt 1 ] || [ "$LATE" -gt 24 ]; then
  errors+=("AUTO_STOP_LATE_HOURS='$LATE' is not 1-24"); LATE=2
fi
[[ "$MIN_MIN" =~ ^[0-9]+$ ]] || { errors+=("AUTO_STOP_MIN_MINUTES='$MIN_MIN' is not a number"); MIN_MIN=30; }
[[ "$now" =~ ^[0-9]+$ ]] || { echo "error: --now must be epoch seconds" >&2; exit 2; }

if [ "${#errors[@]}" -gt 0 ]; then
  for e in "${errors[@]}"; do echo "error: $e" >&2; done
  TZNAME=UTC; target=$(( now + LATE * 3600 )); rule="fallback: invalid settings, $LATE h after boot"
else
  day="$(TZ="$TZNAME" date -d "@$now" +%F)"
  stop_today="$(TZ="$TZNAME" date -d "$day $AT" +%s)"
  day_start="$(TZ="$TZNAME" date -d "$day $DAY_START" +%s)"
  if [ "$now" -ge "$day_start" ] && [ $(( stop_today - now )) -ge $(( MIN_MIN * 60 )) ]; then
    target="$stop_today"; rule="same day $AT"
  else
    target=$(( now + LATE * 3600 )); rule="late or early boot: $LATE h after boot"
  fi
fi

minutes=$(( (target - now + 59) / 60 )); [ "$minutes" -ge 1 ] || minutes=1
stop_at="$(TZ="$TZNAME" date -d "@$target" '+%Y-%m-%d %H:%M %Z')"
booted="$(TZ="$TZNAME" date -d "@$now" '+%Y-%m-%d %H:%M %Z')"
echo "auto-stop: $stop_at (in $minutes min; now $booted; rule: $rule)"

if [ "$dry" = 0 ]; then
  mkdir -p "$STATE_DIR"
  printf '%s\n' "$stop_at" > "$STATE_DIR/stop_at"
  shutdown -h "+$minutes" "recog-mock auto-stop at $stop_at" > /dev/null 2>&1 \
    || { echo "error: shutdown -h +$minutes failed" >&2; exit 1; }
fi
[ "${#errors[@]}" -eq 0 ] || exit 1
