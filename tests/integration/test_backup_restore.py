"""Backup restore test with the pinned Litestream binary and a local file replica.

The instance runs the same restore-test.sh daily against the S3 replica. Skipped when
Litestream is not installed (CI installs the pinned release).
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from app.db.database import Database

REPO = Path(__file__).resolve().parents[2]
RESTORE_TEST = REPO / "infra" / "cdk" / "instance" / "restore-test.sh"
LITESTREAM = os.environ.get("LITESTREAM") or shutil.which("litestream")

pytestmark = pytest.mark.skipif(
    not LITESTREAM or not shutil.which("sqlite3"), reason="litestream and sqlite3 CLI required"
)


def write_config(tmp_path: Path, db: Path) -> Path:
    config = tmp_path / "litestream.yml"
    config.write_text(
        f"dbs:\n  - path: {db}\n    replica:\n      type: file\n      path: {tmp_path / 'replica'}\n"
    )
    return config


def run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, timeout=120, env=env, check=False)


def test_replicated_database_restores_and_passes_integrity_check(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "app.db"
    db_path.parent.mkdir()
    db = Database(db_path)
    db.migrate()
    with db.write() as conn:
        conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('restore-check', '42', '2026-12-13T00:00:00Z')"
        )
    config = write_config(tmp_path, db_path)

    replicate = run(str(LITESTREAM), "replicate", "-config", str(config), "-once", "-force-snapshot")
    assert replicate.returncode == 0, replicate.stderr

    env = {**os.environ, "LITESTREAM": str(LITESTREAM), "PUBLISH_METRIC": "0"}
    result = run("bash", str(RESTORE_TEST), str(config), str(db_path), env=env)
    assert result.returncode == 0, result.stderr
    assert "restore test passed: integrity ok" in result.stdout

    restored = tmp_path / "restored.db"
    out = run(str(LITESTREAM), "restore", "-config", str(config), "-o", str(restored), str(db_path))
    assert out.returncode == 0, out.stderr
    with sqlite3.connect(restored) as conn:
        assert conn.execute("SELECT value FROM app_settings WHERE key = 'restore-check'").fetchone() == (
            "42",
        )
    db.close()


def test_first_boot_restore_never_overwrites_an_existing_database(tmp_path: Path) -> None:
    db_path = tmp_path / "app.db"
    config = write_config(tmp_path, db_path)
    # No replica yet: a new installation starts empty instead of failing.
    fresh = run(
        str(LITESTREAM),
        "restore",
        "-config",
        str(config),
        "-if-db-not-exists",
        "-if-replica-exists",
        str(db_path),
    )
    assert fresh.returncode == 0, fresh.stderr
    assert not db_path.exists()

    db_path.write_bytes(b"")
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE marker (x)")
    existing = run(
        str(LITESTREAM),
        "restore",
        "-config",
        str(config),
        "-if-db-not-exists",
        "-if-replica-exists",
        str(db_path),
    )
    assert existing.returncode == 0, existing.stderr
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'marker'").fetchone()


def test_restore_test_fails_without_a_backup(tmp_path: Path) -> None:
    db_path = tmp_path / "app.db"
    config = write_config(tmp_path, db_path)
    env = {**os.environ, "LITESTREAM": str(LITESTREAM), "PUBLISH_METRIC": "0"}
    result = run("bash", str(RESTORE_TEST), str(config), str(db_path), env=env)
    assert result.returncode != 0


def test_instance_litestream_config_parses(tmp_path: Path) -> None:
    template = (REPO / "infra" / "cdk" / "instance" / "litestream.yml").read_text()
    rendered = (
        template.replace("${BUCKET}", "example-bucket")
        .replace("${AWS_REGION}", "ap-south-1")
        .replace("${KMS_KEY_ARN}", "arn:aws:kms:ap-south-1:439446323592:key/example")
    )
    assert "${" not in rendered
    config = tmp_path / "litestream.yml"
    config.write_text(rendered)
    result = run(str(LITESTREAM), "databases", "-config", str(config))
    assert result.returncode == 0, result.stderr
    assert "/var/lib/onbusiness-gem/app.db" in result.stdout
