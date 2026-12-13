"""Operational metrics as CloudWatch embedded metric format (EMF) records.

Records go by UDP to the CloudWatch agent's EMF listener on the instance. Only counts and
ages are emitted, never identifiers, queries or tender content.
"""

from __future__ import annotations

import json
import logging
import socket
import time
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from app.db.database import iso, utcnow

if TYPE_CHECKING:
    from app.container import Container

log = logging.getLogger(__name__)

Sink = Callable[[dict[str, object]], None]


def emf_record(
    namespace: str,
    environment: str,
    values: dict[str, tuple[float, str]],
    log_group: str | None = None,
) -> dict[str, object]:
    metadata: dict[str, object] = {
        "Timestamp": int(time.time() * 1000),
        "CloudWatchMetrics": [
            {
                "Namespace": namespace,
                "Dimensions": [["Environment"]],
                "Metrics": [{"Name": name, "Unit": unit} for name, (_, unit) in values.items()],
            }
        ],
    }
    if log_group:
        metadata["LogGroupName"] = log_group
    record: dict[str, object] = {"_aws": metadata, "Environment": environment}
    for name, (value, _) in values.items():
        record[name] = value
    return record


def udp_sink(endpoint: str) -> Sink:
    parsed = urlparse(endpoint)
    if parsed.scheme != "udp" or not parsed.hostname or not parsed.port:
        raise ValueError("METRICS_EMF_ENDPOINT must look like udp://127.0.0.1:25888")
    address = (parsed.hostname, parsed.port)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(record: dict[str, object]) -> None:
        try:
            sock.sendto(json.dumps(record, separators=(",", ":")).encode(), address)
        except OSError:
            log.warning("metrics send failed")

    return send


class OpsMetrics:
    def __init__(self, container: Container, sink: Sink | None) -> None:
        self.c = container
        self.sink = sink
        self._since: datetime = utcnow()

    def collect(self) -> dict[str, tuple[float, str]]:
        now = utcnow()
        with self.c.db.read() as conn:
            oldest = conn.execute(
                "SELECT MIN(created_at) FROM work_leases WHERE status = 'pending' AND next_attempt_at <= ?",
                (iso(now),),
            ).fetchone()[0]
            failures = conn.execute(
                "SELECT COUNT(*) FROM work_leases WHERE status = 'failed' AND updated_at > ? AND updated_at <= ?",
                (iso(self._since), iso(now)),
            ).fetchone()[0]
            processing = conn.execute(
                "SELECT COUNT(*) FROM analysis_jobs WHERE status IN ('processing', 'batch_ready')"
            ).fetchone()[0]
        self._since = now
        age = max(0.0, (now - datetime.fromisoformat(oldest)).total_seconds()) if oldest else 0.0
        return {
            "OldestQueuedReadAgeSeconds": (age, "Seconds"),
            "TenderReadFailures": (float(failures), "Count"),
            "ActiveAnalysisJobs": (float(processing), "Count"),
        }

    def emit(self) -> None:
        if self.sink is None:
            return
        try:
            values = self.collect()
        except Exception:
            log.warning("metrics collection failed")
            return
        s = self.c.settings
        self.sink(emf_record(s.metrics_namespace, s.app_env, values, s.metrics_log_group))
