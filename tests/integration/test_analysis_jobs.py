"""Gate 4: anonymous analysis jobs end to end with the worker running against fake GeM and a scripted model."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
import time
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fakes.fake_gem import FakeGemState, make_doc
from fakes.tenders import publish_tender_pdf, ranking_reply, routing_model_reply
from fastapi.testclient import TestClient
from fixtures_common import fake_gem_overrides
from support import ScriptedModel, admin_settings, admin_token

from app.db.database import utcnow

AUTH = {"Authorization": f"Bearer {admin_token()}"}
QUERY = "osmosis purifierqq"
SECRET_CAPABILITY = "capabilityzz unique seller text"
PREFS = {
    "service_states": ["Maharashtra", "Uttar Pradesh"],
    "capabilities": SECRET_CAPABILITY,
    "max_emd_inr": 100000,
    "dpiit_startup": True,
    "mse": None,
    "turnover_lakh": None,
    "experience_years": None,
}


class GatedModel(ScriptedModel):
    """Holds every model call until the test opens the gate, so batch timing is deterministic."""

    def __init__(self, *replies: Any) -> None:
        super().__init__(*replies)
        self.gate = threading.Event()

    async def converse(self, system: str, user: str, *, max_tokens: int) -> Any:
        while not self.gate.is_set():
            await asyncio.sleep(0.01)
        return await super().converse(system, user, max_tokens=max_tokens)


def seed(state: FakeGemState, n: int) -> None:
    for i in range(n):
        state.docs.append(make_doc(i, f"Reverse Osmosis Plant lot {i}", "Water Purification Plant"))
        publish_tender_pdf(state, i)


@pytest.fixture
def make_client(tmp_path: Path, gem_state: FakeGemState, app_factory: Any) -> Any:
    clients: list[TestClient] = []

    def make(model: Any = None, **overrides: Any) -> tuple[TestClient, Any]:
        settings = admin_settings(
            tmp_path, **fake_gem_overrides(worker_poll_interval_s=0.02, lease_seconds=30, **overrides)
        )
        model = model or ScriptedModel(routing_model_reply(ranking_reply(strong=3)))
        client = TestClient(app_factory(run_worker=True, settings=settings, model=model))
        client.__enter__()
        clients.append(client)
        response = client.post(
            "/v1/admin/catalog/refresh", headers={**AUTH, "Idempotency-Key": str(uuid.uuid4())}
        )
        run_id = response.json()["run_id"]
        deadline = time.monotonic() + 20
        while client.get(f"/v1/admin/catalog-runs/{run_id}", headers=AUTH).json()["status"] == "running":
            assert time.monotonic() < deadline
            time.sleep(0.02)
        return client, model

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def start(client: TestClient, key: str | None = None, query: str = QUERY, ip: str = "203.0.113.9") -> Any:
    return client.post(
        "/v1/search",
        json={"query": query, "limit": 50, "start_analysis": True},
        headers={"Idempotency-Key": key or str(uuid.uuid4()), "X-Forwarded-For": ip},
    )


def wait_status(
    client: TestClient, job: dict[str, Any], wanted: str, timeout: float = 30.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = client.get(
            f"/v1/analysis-jobs/{job['job_id']}", headers={"X-Job-Token": job["job_token"]}
        ).json()
        if state["status"] == wanted:
            return dict(state)
        time.sleep(0.03)
    raise AssertionError(f"job did not reach {wanted}: {state}")


def rank(client: TestClient, job: dict[str, Any], prefs: dict[str, Any] = PREFS) -> Any:
    return client.post(
        f"/v1/analysis-jobs/{job['job_id']}/rank", json=prefs, headers={"X-Job-Token": job["job_token"]}
    )


def db_dump(client: TestClient) -> str:
    path = client.app.state.container.settings.database_path
    conn = sqlite3.connect(path)
    parts = []
    for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        for row in conn.execute(f'SELECT * FROM "{table}"'):
            parts.append(repr(row))
    conn.close()
    return "\n".join(parts)


def test_adaptive_batches_10_20_then_stop_and_privacy(
    make_client: Any, gem_state: FakeGemState, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    seed(gem_state, 25)
    model = GatedModel(routing_model_reply(ranking_reply(strong=1)))
    client, _ = make_client(model)

    response = start(client)
    assert response.status_code == 200, response.text
    body = response.json()
    job = body["analysis_job"]
    assert len(body["candidates"]) == 25
    assert (job["status"], job["batch_start"], job["batch_end"], job["max_candidates"]) == (
        "processing",
        1,
        10,
        30,
    )
    assert len(job["job_token"]) >= 43

    # Ranking before the batch is ready is refused without calling the model.
    early = rank(client, job)
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "batch_not_ready"
    assert early.headers["Retry-After"]
    assert model.calls == []
    model.gate.set()

    state = wait_status(client, job, "batch_ready")
    assert state["processed_count"] == 10 and state["ready_count"] == 10
    assert sum(1 for c in state["candidates"] if c["in_current_batch"]) == 10

    first = rank(client, job).json()
    assert first["status"] == "expanding"
    assert (first["next_batch_start"], first["next_batch_end"]) == (11, 20)
    assert first["best_three"][0]["strong_match"] is True
    assert first["best_three"][1]["strong_match"] is False

    wait_status(client, job, "batch_ready")
    second = rank(client, job).json()
    assert (second["status"], second["next_batch_start"], second["next_batch_end"]) == ("expanding", 21, 25)

    wait_status(client, job, "batch_ready")
    final = rank(client, job).json()
    assert final["status"] == "complete"
    assert final["processed_candidates"] == 25
    assert final["more_candidates_available"] is False
    best = final["best_three"]
    assert len(best) == 3
    assert best[0]["emd"]["normalized"] == 50000
    assert all(e.startswith("E") for e in best[0]["evidence_ids"])

    extraction_calls = [c for c in model.calls if not c[0].startswith("You rank")]
    rank_calls = [c for c in model.calls if c[0].startswith("You rank")]
    assert len(extraction_calls) == 25
    assert len(rank_calls) == 3
    assert all(c[2] == 1536 for c in rank_calls)
    assert SECRET_CAPABILITY in rank_calls[0][1]

    # Query text, preferences and the job token never reach the database or logs.
    dump = db_dump(client)
    logs = "\n".join(r.getMessage() + json.dumps(r.__dict__, default=str) for r in caplog.records)
    for secret in ("purifierqq", SECRET_CAPABILITY, "capabilityzz", job["job_token"]):
        assert secret not in dump, secret
        assert secret not in logs, secret

    assert (
        client.get(f"/v1/analysis-jobs/{job['job_id']}", headers={"X-Job-Token": job["job_token"]}).json()[
            "status"
        ]
        == "complete"
    )


def test_three_strong_matches_complete_after_first_batch(make_client: Any, gem_state: FakeGemState) -> None:
    seed(gem_state, 15)
    client, _ = make_client()
    job = start(client).json()["analysis_job"]
    wait_status(client, job, "batch_ready")
    result = rank(client, job).json()
    assert result["status"] == "complete"
    assert [r["strong_match"] for r in result["best_three"]] == [True, True, True]
    assert result["processed_candidates"] == 10
    assert result["more_candidates_available"] is True


def test_stops_after_thirty_even_without_three_strong(make_client: Any, gem_state: FakeGemState) -> None:
    seed(gem_state, 35)
    client, _ = make_client(ScriptedModel(routing_model_reply(ranking_reply(strong=0))))
    job = start(client).json()["analysis_job"]
    for expected in ((11, 20), (21, 30)):
        wait_status(client, job, "batch_ready")
        result = rank(client, job).json()
        assert (result["next_batch_start"], result["next_batch_end"]) == expected
    wait_status(client, job, "batch_ready")
    final = rank(client, job).json()
    assert final["status"] == "complete" and final["processed_candidates"] == 30
    assert final["more_candidates_available"] is True
    assert all(not r["strong_match"] for r in final["best_three"])


def test_ineligible_tenders_never_reach_the_model(make_client: Any, gem_state: FakeGemState) -> None:
    seed(gem_state, 10)
    client, model = make_client()
    job = start(client).json()["analysis_job"]
    wait_status(client, job, "batch_ready")
    before = len(model.calls)
    result = rank(client, job, {**PREFS, "max_emd_inr": 1000}).json()
    assert result["best_three"] == []
    assert len(model.calls) == before
    result = rank(client, job, {**PREFS, "max_emd_inr": None, "service_states": ["Kerala"]}).json()
    assert result["best_three"] == [] and len(model.calls) == before


def test_idempotent_replay_and_conflict(make_client: Any, gem_state: FakeGemState) -> None:
    seed(gem_state, 10)
    client, _ = make_client()
    key = str(uuid.uuid4())
    first = start(client, key).json()["analysis_job"]
    again = start(client, key)
    assert again.status_code == 200
    replay = again.json()["analysis_job"]
    assert replay["job_id"] == first["job_id"]
    assert replay["job_token"] != first["job_token"]
    assert len(again.json()["candidates"]) == 10
    url = f"/v1/analysis-jobs/{first['job_id']}"
    assert client.get(url, headers={"X-Job-Token": replay["job_token"]}).status_code == 200
    assert client.get(url, headers={"X-Job-Token": first["job_token"]}).status_code == 404

    conflict = start(client, key, query="hydrochloric acid")
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "idempotency_conflict"
    with sqlite3.connect(client.app.state.container.settings.database_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM analysis_jobs").fetchone()[0] == 1


def _job_count(client: TestClient) -> int:
    with sqlite3.connect(client.app.state.container.settings.database_path) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM analysis_jobs").fetchone()[0])


def test_abuse_limits_reject_before_enqueue(make_client: Any, gem_state: FakeGemState) -> None:
    seed(gem_state, 10)
    client, model = make_client(analysis_jobs_per_hour=2)
    first = start(client, ip="198.51.100.1")
    assert first.status_code == 200
    busy = start(client, ip="198.51.100.1")
    assert busy.status_code == 429 and busy.json()["error"]["code"] == "active_job_exists"
    assert busy.headers["Retry-After"]
    assert _job_count(client) == 1

    # Once the first job finishes ranking, the per-hour limit still applies.
    job = first.json()["analysis_job"]
    wait_status(client, job, "batch_ready")
    assert rank(client, job).json()["status"] == "complete"
    assert start(client, ip="198.51.100.1").status_code == 200
    container = client.app.state.container
    container.jobs._active_by_ip.clear()
    limited = start(client, ip="198.51.100.1")
    assert limited.status_code == 429 and limited.json()["error"]["code"] == "rate_limited"
    assert _job_count(client) == 2

    # Global queue ceiling and daily AI budget.
    container.settings.analysis_queue_ceiling = 0
    full = start(client, ip="198.51.100.2")
    assert full.status_code == 429 and full.json()["error"]["code"] == "queue_full"
    container.settings.analysis_queue_ceiling = 100
    container.settings.bedrock_daily_input_token_limit = 1
    calls = len(model.calls)
    budget = start(client, ip="198.51.100.3")
    assert budget.status_code == 429 and budget.json()["error"]["code"] == "daily_ai_budget_reached"
    assert _job_count(client) == 2 and len(model.calls) == calls
    # Rejections reveal no internal counts.
    assert set(budget.json()["error"]) == {"code", "message", "retryable", "retry_after_seconds"}


def test_rank_limit_per_job_and_token_checks(make_client: Any, gem_state: FakeGemState) -> None:
    seed(gem_state, 10)
    client, _ = make_client(rank_calls_per_hour_per_job=2)
    job = start(client).json()["analysis_job"]
    wait_status(client, job, "batch_ready")
    assert rank(client, job).status_code == 200
    assert rank(client, job).status_code == 200
    limited = rank(client, job)
    assert limited.status_code == 429 and limited.json()["error"]["code"] == "rate_limited"
    bad = client.get(f"/v1/analysis-jobs/{job['job_id']}", headers={"X-Job-Token": "wrong"})
    assert bad.status_code == 404
    assert client.get(f"/v1/analysis-jobs/{job['job_id']}").status_code == 404
    assert (
        client.get(f"/v1/analysis-jobs/{uuid.uuid4()}", headers={"X-Job-Token": job["job_token"]}).status_code
        == 404
    )


def test_sse_stream_and_resume(make_client: Any, gem_state: FakeGemState) -> None:
    seed(gem_state, 10)
    client, _ = make_client()
    job = start(client).json()["analysis_job"]
    headers = {"X-Job-Token": job["job_token"]}
    wait_status(client, job, "batch_ready")
    assert rank(client, job).json()["status"] == "complete"
    with client.stream("GET", f"/v1/analysis-jobs/{job['job_id']}/events", headers=headers) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        text = "".join(response.iter_text())
    assert text.startswith("retry: 2000")
    events = [block for block in text.split("\n\n") if block.startswith("id: ")]
    assert len(events) == 1
    event_id = int(events[0].split("\n")[0][4:])
    payload = json.loads(events[0].split("data: ", 1)[1])
    assert payload["status"] == "complete" and payload["job_id"] == job["job_id"]
    assert "job_token" not in payload

    with client.stream(
        "GET",
        f"/v1/analysis-jobs/{job['job_id']}/events",
        headers={**headers, "Last-Event-ID": str(event_id)},
    ) as response:
        resumed = "".join(response.iter_text())
    assert "id: " not in resumed


def test_expiry_returns_410_and_removes_job_state(make_client: Any, gem_state: FakeGemState) -> None:
    seed(gem_state, 10)
    client, _ = make_client()
    key = str(uuid.uuid4())
    job = start(client, key).json()["analysis_job"]
    wait_status(client, job, "batch_ready")
    container = client.app.state.container
    with container.db.write() as conn:
        conn.execute(
            "INSERT INTO push_targets (target_id, platform, token_hmac, enabled, expires_at, created_at) "
            "VALUES ('t1', 'android', 'h', 1, '2030-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute("INSERT INTO job_push_targets (job_id, target_id) VALUES (?, 't1')", (job["job_id"],))
    assert container.jobs.expire(utcnow() + timedelta(hours=25)) == 1

    url = f"/v1/analysis-jobs/{job['job_id']}"
    for response in (
        client.get(url, headers={"X-Job-Token": job["job_token"]}),
        rank(client, job),
        client.get(f"{url}/events", headers={"X-Job-Token": job["job_token"]}),
    ):
        assert response.status_code == 410 and response.json()["error"]["code"] == "job_expired"
    with sqlite3.connect(container.settings.database_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM analysis_job_candidates").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM job_push_targets").fetchone()[0] == 0
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM idempotency_keys WHERE endpoint_scope = 'search:analysis'"
            ).fetchone()[0]
            == 0
        )
        assert conn.execute("SELECT job_token_digest FROM analysis_jobs").fetchone()[0] == ""
        assert conn.execute("SELECT COUNT(*) FROM tender_reads WHERE state = 'READY'").fetchone()[0] == 10
    # The same key now starts a fresh job instead of replaying the expired one.
    fresh = start(client, key, ip="192.0.2.50")
    assert fresh.status_code == 200 and fresh.json()["analysis_job"]["job_id"] != job["job_id"]


def test_search_without_analysis_stores_nothing(make_client: Any, gem_state: FakeGemState) -> None:
    seed(gem_state, 5)
    client, _ = make_client()
    response = client.post("/v1/search", json={"query": QUERY, "limit": 50, "start_analysis": False})
    assert response.status_code == 200 and response.json()["analysis_job"] is None
    assert _job_count(client) == 0
    with sqlite3.connect(client.app.state.container.settings.database_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM idempotency_keys").fetchone()[0] <= 1
