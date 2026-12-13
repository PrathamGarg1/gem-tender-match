from __future__ import annotations

import json
import socket
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db.database import iso, utcnow
from app.main import create_app
from app.ops.metrics import emf_record, udp_sink
from tests.support import HashingEmbedder
from tests.support import test_settings as make_settings


def test_metrics_report_queue_age_and_failures_without_identifiers(tmp_path: Path) -> None:
    records: list[dict[str, object]] = []
    app = create_app(
        make_settings(tmp_path), run_worker=False, embedder=HashingEmbedder(), metrics_sink=records.append
    )
    with TestClient(app):
        container = app.state.container
        now = utcnow()
        with container.db.write() as conn:
            rows = [
                ("read:A", "pending", now - timedelta(seconds=300), now - timedelta(seconds=1)),
                ("read:B", "pending", now - timedelta(seconds=900), now + timedelta(seconds=600)),
                ("read:C", "failed", now - timedelta(seconds=50), now),
                ("read:D", "leased", now - timedelta(seconds=2000), now),
            ]
            for key, status, created, next_attempt in rows:
                conn.execute(
                    "INSERT INTO work_leases (work_key, kind, subject, status, next_attempt_at, created_at, "
                    "updated_at) VALUES (?, 'tender_read', ?, ?, ?, ?, ?)",
                    (key, f"GEM/2026/B/{key[-1]}", status, iso(next_attempt), iso(created), iso(now)),
                )
        container.metrics._since = now - timedelta(seconds=60)
        container.metrics.emit()
        container.metrics.emit()

    first, second = records
    assert first["OldestQueuedReadAgeSeconds"] == pytest.approx(300, abs=5)
    assert first["TenderReadFailures"] == 1
    assert second["TenderReadFailures"] == 0
    assert first["Environment"] == "test"
    metrics = first["_aws"]["CloudWatchMetrics"][0]  # type: ignore[index]
    assert metrics["Namespace"] == "OnBusinessGem"
    assert {m["Name"] for m in metrics["Metrics"]} == {
        "OldestQueuedReadAgeSeconds",
        "TenderReadFailures",
        "ActiveAnalysisJobs",
    }
    assert "GEM/2026" not in json.dumps(records)


def test_udp_sink_sends_one_datagram_per_record() -> None:
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(2)
    port = receiver.getsockname()[1]
    send = udp_sink(f"udp://127.0.0.1:{port}")
    send(emf_record("OnBusinessGem", "production", {"TenderReadFailures": (2.0, "Count")}))
    payload = json.loads(receiver.recv(65535))
    receiver.close()
    assert payload["TenderReadFailures"] == 2.0
    assert payload["_aws"]["CloudWatchMetrics"][0]["Dimensions"] == [["Environment"]]
    with pytest.raises(ValueError):
        udp_sink("tcp://127.0.0.1:25888")
