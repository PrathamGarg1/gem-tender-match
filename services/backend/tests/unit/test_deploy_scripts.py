"""The owner deploy scripts refuse to act without the right account and a typed confirmation.

`aws` and `pnpm` are replaced by recorders on PATH, so nothing reaches AWS.
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
DEPLOY = ROOT / "scripts" / "deploy"
STACK_SETTINGS = {"DOMAIN_NAME": "api.example.in", "HOSTED_ZONE_ID": "Z1", "HOSTED_ZONE_NAME": "example.in"}


def fake_bin(tmp_path: Path, account: str) -> tuple[Path, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.log"
    for name, body in {
        "aws": f'if [ "$1 $2" = "sts get-caller-identity" ]; then echo {account}; fi\n'
        'if [ "$1 $2" = "route53 get-hosted-zone" ]; then echo "$HOSTED_ZONE_NAME.,false"; fi',
        "pnpm": "",
    }.items():
        path = bin_dir / name
        path.write_text(f'#!/bin/bash\necho "{name} $*" >> "{calls}"\n{body}\n')
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return bin_dir, calls


def run(
    script: str,
    tmp_path: Path,
    env: dict[str, str],
    account: str = "439446323592",
    args: tuple[str, ...] = (),
) -> tuple[int, str, str]:
    bin_dir, calls = fake_bin(tmp_path, account)
    full_env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path), **env}
    proc = subprocess.run(
        ["bash", str(DEPLOY / script), *args],
        env=full_env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return proc.returncode, proc.stderr, calls.read_text() if calls.exists() else ""


def test_environment_name_is_required(tmp_path: Path) -> None:
    code, err, calls = run("deploy.sh", tmp_path, {})
    assert code == 2
    assert "ENV_NAME" in err
    assert calls == ""


def test_wrong_account_stops_before_any_cdk_call(tmp_path: Path) -> None:
    code, err, calls = run(
        "deploy.sh", tmp_path, {"ENV_NAME": "prod", **STACK_SETTINGS}, account="111111111111"
    )
    assert code == 1
    assert "expected 439446323592" in err
    assert "pnpm" not in calls


def test_deploy_without_typed_confirmation_only_diffs(tmp_path: Path) -> None:
    code, err, calls = run("deploy.sh", tmp_path, {"ENV_NAME": "prod", **STACK_SETTINGS})
    assert code == 1
    assert "confirmation" in err
    assert "cdk diff OnBusinessGem-Prod-Stateful OnBusinessGem-Prod-App -c envName=prod" in calls
    assert "cdk deploy" not in calls


@pytest.mark.parametrize(
    "script", ["update_instance.sh", "restore_sqlite.sh", "bootstrap.sh", "rotate_hmac_secret.sh"]
)
def test_mutating_scripts_need_confirmation(tmp_path: Path, script: str) -> None:
    args = ("job-token",) if script == "rotate_hmac_secret.sh" else ()
    code, _, calls = run(script, tmp_path, {"ENV_NAME": "dev", **STACK_SETTINGS}, args=args)
    assert code == 1
    assert "send-command" not in calls
    assert "cdk bootstrap" not in calls
    assert "put-secret-value" not in calls


def test_restore_rejects_malformed_timestamp(tmp_path: Path) -> None:
    bin_dir, _ = fake_bin(tmp_path, "439446323592")
    proc = subprocess.run(
        ["bash", str(DEPLOY / "restore_sqlite.sh"), "yesterday; rm -rf /"],
        env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "ENV_NAME": "prod"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 2
    assert "RFC 3339" in proc.stderr


def test_validation_report_rejects_anything_but_bid_numbers(tmp_path: Path) -> None:
    bids = tmp_path / "bids.txt"
    bids.write_text("GEM/2026/B/123\nGEM/2026/B/1; reboot\n")
    code, err, calls = run("validation_report.sh", tmp_path, {"ENV_NAME": "prod"}, args=(str(bids),))
    assert code == 2
    assert "Not a GeM bid number: GEM/2026/B/1;reboot" in err
    assert calls == ""


def test_validation_report_remote_command_runs_the_read_only_report(tmp_path: Path) -> None:
    """The exact SSM command string, run by a shell with a stand-in for docker, reads the report."""
    import json
    import sqlite3
    import sys

    from app.db.database import Database

    db = tmp_path / "app.db"
    Database(db).migrate()
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO tender_reads (bid_number, listing_revision, state, duration_ms, updated_at) "
            "VALUES ('GEM/2026/B/7', 'r', 'READY', 1200, 'now')"
        )
    bids = tmp_path / "bids.txt"
    bids.write_text("GEM/2026/B/7\r\n\nGEM/2026/R/8\n")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.log"
    scripts = {
        "aws": f"""echo "$*" >> "{calls}"
case "$1 $2" in
  "sts get-caller-identity") echo 439446323592 ;;
  "cloudformation describe-stacks") echo i-0123 ;;
  "ssm send-command") echo cmd-1 ;;
  "ssm get-command-invocation") case "$*" in *Status*) echo Success ;; *) echo ok ;; esac ;;
esac""",
        "docker": 'shift 3; exec "$@"',
    }
    for name, body in scripts.items():
        path = bin_dir / name
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path), "ENV_NAME": "prod"}
    proc = subprocess.run(
        ["bash", str(DEPLOY / "validation_report.sh"), str(bids)],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    sent = [line for line in calls.read_text().splitlines() if line.startswith("ssm send-command")]
    assert len(sent) == 2
    parameters = sent[0].split("--parameters ", 1)[1].split(" --query", 1)[0]
    remote = json.loads(parameters.split("commands=[", 1)[1].split("],executionTimeout", 1)[0])

    python_dir = str(Path(sys.executable).parent)
    remote_env = {**env, "PATH": f"{bin_dir}:{python_dir}:{os.environ['PATH']}", "DATABASE_PATH": str(db)}
    out = subprocess.run(
        ["sh", "-c", remote], env=remote_env, capture_output=True, text=True, timeout=60, check=True
    )
    summary = json.loads(out.stdout)
    assert summary["tenders_requested"] == 2 and summary["tenders_read"] == 1
    assert summary["tenders_not_read"] == ["GEM/2026/R/8"]
    assert "tenders" not in summary


@pytest.mark.parametrize(
    ("zone", "code", "expected"),
    [
        (
            "mobile.onbusiness.in.,false",
            1,
            "domain api.mobile.onbusiness.in in hosted zone mobile.onbusiness.in (Z10186111GMKA8FBDSBOM)",
        ),
        ("onbusiness.in.,false", 2, "expected public zone mobile.onbusiness.in"),
        ("mobile.onbusiness.in.,true", 2, "expected public zone mobile.onbusiness.in"),
    ],
)
def test_domain_defaults_and_read_only_zone_check(
    tmp_path: Path, zone: str, code: int, expected: str
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.log"
    aws = bin_dir / "aws"
    aws.write_text(
        f"""#!/bin/bash
echo "aws $*" >> "{calls}"
case "$1 $2" in
  "sts get-caller-identity") echo 439446323592 ;;
  "route53 get-hosted-zone") echo '{zone}' ;;
esac
"""
    )
    aws.chmod(aws.stat().st_mode | stat.S_IEXEC)
    pnpm = bin_dir / "pnpm"
    pnpm.write_text(f'#!/bin/bash\necho "pnpm $*" >> "{calls}"\n')
    pnpm.chmod(pnpm.stat().st_mode | stat.S_IEXEC)
    proc = subprocess.run(
        ["bash", str(DEPLOY / "deploy.sh")],
        env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path), "ENV_NAME": "prod"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    # Exit 1 is the refused confirmation after a successful check; nothing is deployed.
    assert proc.returncode == code, proc.stderr
    assert expected in proc.stderr
    log = calls.read_text()
    assert "route53 get-hosted-zone --id Z10186111GMKA8FBDSBOM" in log
    assert "cdk deploy" not in log
    assert ("cdk diff" in log) == (code == 1)
