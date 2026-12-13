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
        "aws": f'if [ "$1 $2" = "sts get-caller-identity" ]; then echo {account}; fi',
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
