"""Auto-stop rule, boot-time units and the user-facing `connect` command.

scripts/ec2/autostop.sh is exercised for real (``--dry-run --now``); the AWS-side
scripts are checked as text, since they need an account to run.
"""

import base64
import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
AUTOSTOP = ROOT / "scripts" / "ec2" / "autostop.sh"
AWS_SCRIPT = ROOT / "scripts" / "aws" / "recog-aws.sh"
JST = timezone(timedelta(hours=9))

needs_tz = pytest.mark.skipif(
    shutil.which("date") is None or not Path("/usr/share/zoneinfo/Asia/Tokyo").exists(),
    reason="needs GNU date and the tz database (absent in the slim image)",
)


def run_autostop(when: datetime | None, **env: str) -> subprocess.CompletedProcess:
    args = ["bash", str(AUTOSTOP), "--dry-run"]
    if when is not None:
        args += ["--now", str(int(when.timestamp()))]
    return subprocess.run(args, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", **env}, check=False)


def decision(when: datetime, **env: str) -> str:
    proc = run_autostop(when, **env)
    assert proc.returncode == 0, proc.stderr
    match = re.match(r"auto-stop: (\d{4}-\d\d-\d\d \d\d:\d\d \S+) \(in (\d+) min;", proc.stdout)
    assert match, proc.stdout
    return f"{match.group(1)} +{match.group(2)}"


# ------------------------------------------------------------------ the rule

@needs_tz
@pytest.mark.parametrize(
    ("boot", "expected"),
    [
        ((2026, 12, 3, 10, 0), "2026-12-03 22:00 JST +720"),   # daytime: same day 22:00
        ((2026, 12, 4, 6, 0), "2026-12-04 22:00 JST +960"),    # day starts at 06:00
        ((2026, 12, 3, 21, 29), "2026-12-03 22:00 JST +31"),   # >= 30 min left: still 22:00
        ((2026, 12, 3, 21, 31), "2026-12-03 23:31 JST +120"),  # < 30 min left: 2 h after boot
        ((2026, 12, 3, 22, 0), "2026-12-04 00:00 JST +120"),   # late boot
        ((2026, 12, 3, 23, 30), "2026-12-04 01:30 JST +120"),
        ((2026, 12, 4, 5, 59), "2026-12-04 07:59 JST +120"),   # early boot
    ],
)
def test_default_rule(boot, expected):
    assert decision(datetime(*boot, tzinfo=JST)) == expected


@needs_tz
def test_settings_are_honoured():
    boot = datetime(2026, 12, 3, 9, 0, tzinfo=JST)
    assert decision(boot, AUTO_STOP_AT="18:30") == "2026-12-03 18:30 JST +570"
    late = datetime(2026, 12, 3, 23, 0, tzinfo=JST)
    assert decision(late, AUTO_STOP_LATE_HOURS="5") == "2026-12-04 04:00 JST +300"
    # Another zone: 22:00 UTC is 07:00 JST the next morning.
    assert decision(datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc), AUTO_STOP_TZ="UTC") == "2026-12-03 22:00 UTC +720"


def test_off_disables():
    proc = run_autostop(None, AUTO_STOP_AT="off")
    assert proc.returncode == 0
    assert "disabled" in proc.stdout


@pytest.mark.parametrize(
    "env",
    [
        {"AUTO_STOP_AT": "25:00"},
        {"AUTO_STOP_AT": "22"},
        {"AUTO_STOP_TZ": "Mars/Base"},
        {"AUTO_STOP_LATE_HOURS": "0"},
        {"AUTO_STOP_LATE_HOURS": "x"},
    ],
)
def test_invalid_settings_never_disable_the_guard(env):
    proc = run_autostop(datetime(2026, 12, 3, 10, 0, tzinfo=JST), **env)
    assert proc.returncode == 1
    assert "error:" in proc.stderr
    # Falls back to a power-off a few hours after boot, never to "no stop".
    assert re.search(r"auto-stop: .* \(in 120 min; .*fallback", proc.stdout), proc.stdout


def test_real_run_schedules_through_shutdown_and_records_the_time():
    text = AUTOSTOP.read_text(encoding="utf-8")
    assert 'shutdown -h "+$minutes"' in text
    assert '> "$STATE_DIR/stop_at"' in text
    assert "STATE_DIR=\"${AUTO_STOP_STATE_DIR:-/run/recog-autostop}\"" in text


# ------------------------------------------------------- installation paths

def test_install_writes_an_enabled_boot_unit():
    text = AUTOSTOP.read_text(encoding="utf-8")
    for needle in (
        "/usr/local/sbin/recog-autostop",
        "/etc/default/recog-autostop",
        "/etc/systemd/system/recog-autostop.service",
        "EnvironmentFile=-/etc/default/recog-autostop",
        "WantedBy=multi-user.target",
        "systemctl enable recog-autostop.service",
        "systemctl restart recog-autostop.service",
    ):
        assert needle in text, needle


def test_first_boot_user_data_installs_the_same_script():
    proc = subprocess.run(
        ["bash", str(AWS_SCRIPT), "userdata"],
        capture_output=True, text=True, check=True,
        env={"PATH": "/usr/bin:/bin", "AWS_REGION": "us-east-1", "RECOG_AWS_ENV": "/nonexistent"},
    )
    payload = re.search(r"echo '([A-Za-z0-9+/=]+)' \| base64 -d", proc.stdout)
    assert payload, proc.stdout
    assert base64.b64decode(payload.group(1)) == AUTOSTOP.read_bytes()
    assert "AUTO_STOP_AT='22:00' AUTO_STOP_TZ='Asia/Tokyo' AUTO_STOP_LATE_HOURS='2'" in proc.stdout
    assert '--install' in proc.stdout
    assert len(proc.stdout.encode()) < 16 * 1024  # EC2 user-data limit


def test_setup_installs_both_boot_units_and_passes_the_settings():
    setup = (ROOT / "scripts" / "ec2" / "setup.sh").read_text(encoding="utf-8")
    assert "bash scripts/ec2/autostop.sh --install" in setup
    assert "/etc/systemd/system/recog-app.service" in setup
    assert "ExecStart=$APP_DIR/scripts/ec2/app.sh up" in setup
    assert "After=docker.service network-online.target recog-autostop.service" in setup
    assert "systemctl enable recog-app.service" in setup
    aws = AWS_SCRIPT.read_text(encoding="utf-8")
    assert "export AUTO_STOP_AT='$AUTO_STOP_AT' AUTO_STOP_TZ='$AUTO_STOP_TZ'" in aws
    assert "AUTO_STOP_MINUTES:=" not in aws  # the first-boot-only timer is gone


def test_the_stop_time_reaches_the_page():
    app_sh = (ROOT / "scripts" / "ec2" / "app.sh").read_text(encoding="utf-8")
    assert 'RECOG_SCHEDULED_STOP="$(cat /run/recog-autostop/stop_at' in app_sh
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert 'RECOG_SCHEDULED_STOP: "${RECOG_SCHEDULED_STOP:-}"' in compose
    ui = (ROOT / "app" / "ui.py").read_text(encoding="utf-8")
    assert 'elem_id="scheduled-stop"' in ui


def test_start_waits_instead_of_recreating_the_container():
    aws = AWS_SCRIPT.read_text(encoding="utf-8")
    body = re.search(r"^cmd_start\(\) \{\n(.*?)^\}", aws, re.S | re.M).group(1)
    assert "cmd_app wait" in body
    assert "cmd_app up" not in body  # would race recog-app.service at boot


# --------------------------------------------------------- connect (users)

def _function(text: str, name: str) -> str:
    match = re.search(rf"^{name}\(\) \{{\n(.*?)^\}}", text, re.S | re.M)
    assert match, name
    return match.group(1)


def test_connect_needs_only_the_documented_user_permissions():
    """docs/deploy_ec2.md §3 grants users exactly these calls; keep them in sync."""
    aws = AWS_SCRIPT.read_text(encoding="utf-8")
    body = "".join(
        _function(aws, name)
        for name in ("cmd_connect", "connect_cleanup", "instance_id", "probe_local", "use_windows_plugin")
    )
    calls = set(re.findall(r"\baws_? (ec2|ssm) ([a-z-]+)(?: (instance-[a-z]+))?", body))
    assert calls == {
        ("ec2", "describe-instances", ""),
        ("ec2", "start-instances", ""),
        ("ec2", "wait", "instance-stopped"),   # DescribeInstances
        ("ec2", "wait", "instance-running"),   # DescribeInstances
        ("ssm", "start-session", ""),
        ("ssm", "terminate-session", ""),
    }, calls
    assert "--document-name AWS-StartPortForwardingSession" in body
    assert "ssm_exec" not in body and "cmd_app" not in body  # no remote commands


def test_connect_gives_up_when_the_app_stops_answering():
    """Verification: the SSM session stayed "Connected" 6 min after the auto power-off."""
    aws = AWS_SCRIPT.read_text(encoding="utf-8")
    connect = _function(aws, "cmd_connect")
    assert 'fails * 20 )) -ge "$CONNECT_LOST_SEC"' in connect
    assert "has not answered for" in connect
    assert ': "${CONNECT_LOST_SEC:=60}"' in aws


def test_connect_refuses_a_busy_local_port_and_never_uses_a_proxy():
    aws = AWS_SCRIPT.read_text(encoding="utf-8")
    connect = _function(aws, "cmd_connect")
    assert 'already answers' in connect
    probe = _function(aws, "probe_local")
    assert "ProxyHandler({})" in probe
    assert "--noproxy '*'" in probe


def test_documented_user_policy_grants_exactly_the_connect_calls():
    doc = ROOT / "docs" / "deploy_ec2.md"
    if not doc.exists():
        pytest.skip("docs/ is not in the Docker image (.dockerignore)")
    deploy = doc.read_text(encoding="utf-8")
    section = deploy.split("### 3.2 利用者", 1)[1].split("\n### ", 1)[0]
    policy = json.loads(re.search(r"```json\n(.*?)```", section, re.S).group(1))
    actions = {s["Action"] for s in policy["Statement"]}
    assert actions == {"ec2:DescribeInstances", "ec2:StartInstances", "ssm:StartSession", "ssm:TerminateSession"}
    assert all(s["Effect"] == "Allow" for s in policy["Statement"])
    resources = [s["Resource"] for s in policy["Statement"] if s["Action"] == "ssm:StartSession"]
    assert "arn:aws:ssm:<region>::document/AWS-StartPortForwardingSession" in resources
    assert "AWS-StartInteractiveCommand" not in section.split("```json", 1)[1]  # no remote commands
    start = next(s for s in policy["Statement"] if s["Action"] == "ec2:StartInstances")
    assert start["Condition"]["StringEquals"]["aws:ResourceTag/Project"] == "<STACK>"
