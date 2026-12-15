"""Local end-to-end: real HTTP servers for fake GeM and the API, driven like the apps drive them.

The API runs with its real worker, SQLite file, object store, GeM client, document reader and
rules; only Bedrock (scripted replies), SNS (in-memory) and the embedder (deterministic
hashing) are substituted. No AWS and no live GeM.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from fakes.catalog import seed_demo_catalog
from fakes.fake_gem import FakeGemState, create_fake_gem
from fakes.tenders import ranking_reply, routing_model_reply
from support import (
    SNS_APPS,
    FakeSns,
    HashingEmbedder,
    ScriptedModel,
    admin_settings,
    admin_token,
    admin_verifier,
)

from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
SECRET_QUERY_WORD = "kingfisher"
SECRET_CAPABILITY = "heron-grade membranes"
DEVICE_TOKEN = "fcm-e2e-device-token-" + "z" * 140


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class ServerThread:
    def __init__(self, app: Any, port: int) -> None:
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> ServerThread:
        self.thread.start()
        deadline = time.monotonic() + 20
        while not self.server.started:
            assert time.monotonic() < deadline, "server did not start"
            time.sleep(0.02)
        return self

    def __exit__(self, *_: object) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=20)


@dataclass
class Stack:
    base: str
    http: httpx.Client
    gem: FakeGemState
    sns: FakeSns
    model: ScriptedModel
    db_path: Path
    admin: dict[str, str]


@pytest.fixture
def stack(tmp_path: Path) -> Iterator[Stack]:
    gem_port, api_port = free_port(), free_port()
    gem = FakeGemState()
    seed_demo_catalog(gem, f"http://127.0.0.1:{gem_port}", per_family=9)
    sns = FakeSns()
    model = ScriptedModel(routing_model_reply(ranking_reply(strong=2)))
    settings = admin_settings(
        tmp_path,
        gem_bidplus_base_url=f"http://127.0.0.1:{gem_port}",
        gem_allow_insecure_test_hosts=True,
        gem_bidplus_rps=200.0,
        gem_host_rps=200.0,
        retry_delays_s="0,0,0",
        worker_poll_interval_s=0.05,
        push_provider="sns",
        api_public_url=f"http://127.0.0.1:{api_port}",
        log_level="DEBUG",
        **SNS_APPS,
    )
    app = create_app(
        settings,
        run_worker=True,
        embedder=HashingEmbedder(),
        model=model,
        push_gateway=sns,
        admin_auth=admin_verifier(settings),
    )
    with ServerThread(create_fake_gem(gem), gem_port), ServerThread(app, api_port):
        base = f"http://127.0.0.1:{api_port}"
        with httpx.Client(base_url=base, timeout=15.0) as http:
            yield Stack(
                base=base,
                http=http,
                gem=gem,
                sns=sns,
                model=model,
                db_path=settings.database_path,
                admin={"Authorization": f"Bearer {admin_token()}"},
            )


def poll(fetch: Any, done: Any, timeout: float = 30.0) -> Any:
    deadline = time.monotonic() + timeout
    while True:
        value = fetch()
        if done(value):
            return value
        assert time.monotonic() < deadline, f"timed out; last value {value}"
        time.sleep(0.05)


def refresh_catalog(s: Stack) -> dict[str, Any]:
    key = str(uuid.uuid4())
    first = s.http.post("/v1/admin/catalog/refresh", headers={**s.admin, "Idempotency-Key": key})
    assert first.status_code == 202, first.text
    again = s.http.post("/v1/admin/catalog/refresh", headers={**s.admin, "Idempotency-Key": key})
    assert again.json()["run_id"] == first.json()["run_id"]
    run_id = first.json()["run_id"]
    run: dict[str, Any] = poll(
        lambda: s.http.get(f"/v1/admin/catalog-runs/{run_id}", headers=s.admin).json(),
        lambda r: r["status"] not in ("running", "cancelling"),
    )
    return run


def db_text(path: Path) -> str:
    conn = sqlite3.connect(path)
    try:
        rows = []
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
            rows.extend(repr(r) for r in conn.execute(f'SELECT * FROM "{table}"'))
        return "\n".join(rows)
    finally:
        conn.close()


def test_seller_journey_over_http(stack: Stack, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    s = stack
    assert s.http.get("/v1/health/live").json() == {"status": "ok"}
    not_ready = s.http.get("/v1/health/ready")
    assert not_ready.status_code == 503 and not_ready.json()["checks"]["catalog_index"] is False

    # Owner: the catalog admin is open, then the first catalog refresh.
    assert s.http.get("/v1/admin/me").json()["groups"] == ["admins"]
    run = refresh_catalog(s)
    assert run["status"] == "succeeded", run
    assert run["num_found"] == 54
    assert s.http.get("/v1/health/ready").status_code == 200
    feed = s.http.get("/v1/tenders", params={"limit": 5}).json()
    assert len(feed["items"]) == 5

    # Seller: search, then analysis of the first batch with a push registration.
    plain = s.http.post("/v1/search", json={"query": "solar street light", "limit": 5}).json()
    assert all("Solar" in c["title"] for c in plain["candidates"])
    for shortcut, expected in [
        ("RO plant", "Osmosis"),
        ("Solar lights", "Solar"),
        ("CCTV", "CCTV"),
        ("UPS", "UPS"),
    ]:
        browse = s.http.post(
            "/v1/search", json={"query": shortcut, "limit": 50, "start_analysis": False}
        ).json()
        assert expected in browse["candidates"][0]["title"]
        assert browse["analysis_job"] is None

    started = s.http.post(
        "/v1/search",
        json={"query": f"reverse osmosis plant {SECRET_QUERY_WORD}", "limit": 50, "start_analysis": True},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert started.status_code == 200, started.text
    job = started.json()["analysis_job"]
    assert (job["batch_start"], job["batch_end"]) == (1, 50)
    # One active analysis per client: a second start from the same device is refused.
    second = s.http.post(
        "/v1/search",
        json={"query": "office chair", "limit": 10, "start_analysis": True},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert second.status_code == 429 and second.json()["error"]["code"] == "active_job_exists"

    token = {"X-Job-Token": job["job_token"]}
    registered = s.http.put(
        f"/v1/analysis-jobs/{job['job_id']}/notification",
        json={"platform": "android", "native_device_token": DEVICE_TOKEN},
        headers=token,
    )
    assert registered.status_code == 200 and registered.json()["registered"] is True

    state = poll(
        lambda: s.http.get(f"/v1/analysis-jobs/{job['job_id']}", headers=token).json(),
        lambda j: j["status"] != "processing",
    )
    assert state["status"] == "batch_ready"
    assert state["processed_count"] == 50
    assert sum(c["in_current_batch"] for c in state["candidates"]) == 50

    # The push says only "ready" and carries the job ID; nothing about the search.
    poll(lambda: len(s.sns.published), lambda n: n >= 1, timeout=10)
    _, message, _ = s.sns.published[0]
    assert job["job_id"] in message
    assert SECRET_QUERY_WORD not in message and "osmosis" not in message.lower()

    preferences = {
        "service_states": ["Maharashtra"],
        "capabilities": SECRET_CAPABILITY,
        "max_emd_inr": 100000,
        "mse": True,
    }
    best = s.http.post(f"/v1/analysis-jobs/{job['job_id']}/rank", json=preferences, headers=token)
    assert best.status_code == 200, best.text
    body = best.json()
    assert body["status"] == "complete" and body["ranking_method"] == "ai"
    assert len(body["recommendations"]) == 5
    assert body["best_three"] == body["recommendations"][:3]
    batch_bids = {c["bid_number"] for c in state["candidates"] if c["in_current_batch"]}
    for rec in body["recommendations"]:
        assert rec["bid_number"] in batch_bids
        assert rec["evidence_ids"]
        assert rec["emd"] is not None and rec["emd"]["status"] == "found" and rec["emd"]["evidence_ids"]

    # Detail with evidence, labelled rules and a BoQ attachment where the tender has one.
    top = body["recommendations"][0]["bid_number"]
    detail = s.http.get(f"/v1/tenders/{top}").json()
    assert detail["read_status"] == "ready"
    assert detail["evidence"] and detail["requirements"]
    with_boq = next(
        c["bid_number"]
        for c in state["candidates"]
        if c["in_current_batch"] and int(c["bid_number"][-2:]) % 4 == 0
    )
    boq_detail = s.http.get(f"/v1/tenders/{with_boq}").json()
    assert boq_detail["boq_rows"], boq_detail["attachments"]

    # The Gate A/B metrics report over the same reads.
    bids_file = s.db_path.parent / "gate-bids.txt"
    bids_file.write_text("\n".join(sorted(batch_bids)) + "\nGEM/2099/B/0\n")
    report_run = subprocess.run(
        [sys.executable, "-m", "app.ops.validation", "--db", str(s.db_path), "--bids", str(bids_file)],
        capture_output=True,
        text=True,
        check=True,
    )
    report = json.loads(report_run.stdout)
    assert report["tenders_requested"] == 51 and report["tenders_read"] == 50
    assert report["tenders_not_read"] == ["GEM/2099/B/0"]
    assert report["read_states"] == {"READY": 50}
    assert report["file_types"]["pdf"] >= 50 and report["file_types"].get("xlsx", 0) >= 1
    assert report["attachments"]["read"] == report["attachments"]["expected"] >= 1
    assert report["pages"]["native_text"] > 0 and report["pages"]["ocr_failed"] == 0
    assert report["duration_ms"]["median"] is not None and report["retries"]["failed"] == 0
    assert all(t["unsupported_claims_dropped"] == 0 for t in report["tenders"])

    # Universal-link fallback page and notification removal.
    page = s.http.get(f"/analysis/{job['job_id']}")
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    assert job["job_token"] not in page.text
    assert s.http.delete(f"/v1/analysis-jobs/{job['job_id']}/notification", headers=token).status_code == 204

    # Privacy: the query, preferences, job token and device token never reach storage or logs.
    stored = db_text(s.db_path)
    logs = "\n".join(r.getMessage() + " " + json.dumps(r.__dict__, default=str) for r in caplog.records)
    for secret in (SECRET_QUERY_WORD, SECRET_CAPABILITY, job["job_token"], DEVICE_TOKEN):
        assert secret not in stored
        assert secret not in logs


def test_generated_typescript_client_journey(stack: Stack) -> None:
    """The built @onbusiness/api-client, as the apps use it, against the same running server."""
    node = shutil.which("node")
    dist = ROOT / "packages" / "api-client" / "dist" / "index.js"
    if node is None or not dist.exists():
        pytest.skip("node or the built api-client is missing; run `make ts-build`")
    assert refresh_catalog(stack)["status"] == "succeeded"
    s = stack
    result = subprocess.run(
        [node, str(ROOT / "tests" / "e2e" / "client_journey.mjs")],
        env={**os.environ, "BASE_URL": s.base, "ADMIN_TOKEN": admin_token()},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout.strip().splitlines()[-1])
    assert summary["live"] == "ok" and summary["adminGroups"] == ["admins"]
    assert summary["processed"] == 10 and summary["recommendations"] == 5 and summary["wrongToken"] == 404
