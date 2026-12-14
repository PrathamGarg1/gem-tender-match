"""Gate 6: anonymous push registration, SNS reconciliation, delivery and expiry with a fake SNS."""

from __future__ import annotations

import json
import logging
import sqlite3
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
from support import SNS_APPS, FakeSns, ScriptedModel, admin_settings, admin_token

from app.db.database import utcnow
from app.notifications.gateway import PushError, classify
from app.notifications.service import BODY, TITLE

AUTH = {"Authorization": f"Bearer {admin_token()}"}
DEVICE_TOKEN = "fcm-native-token-" + "x" * 140
ROTATED_TOKEN = "fcm-native-token-" + "y" * 140


@pytest.fixture
def env(tmp_path: Path, gem_state: FakeGemState, app_factory: Any) -> Any:
    clients: list[TestClient] = []

    def make(sns: FakeSns | None = None, worker: bool = True, **overrides: Any) -> tuple[TestClient, FakeSns]:
        for i in range(len(gem_state.docs), 10):
            gem_state.docs.append(make_doc(i, f"Reverse Osmosis Plant lot {i}", "Water Purification Plant"))
            publish_tender_pdf(gem_state, i)
        sns = sns or FakeSns()
        settings = admin_settings(
            tmp_path,
            **fake_gem_overrides(
                worker_poll_interval_s=0.02, push_provider="sns", **{**SNS_APPS, **overrides}
            ),
        )
        model = ScriptedModel(routing_model_reply(ranking_reply(strong=3)))
        client = TestClient(app_factory(run_worker=worker, settings=settings, model=model, push_gateway=sns))
        client.__enter__()
        clients.append(client)
        run_id = client.post(
            "/v1/admin/catalog/refresh", headers={**AUTH, "Idempotency-Key": str(uuid.uuid4())}
        ).json()["run_id"]
        deadline = time.monotonic() + 20
        while client.get(f"/v1/admin/catalog-runs/{run_id}", headers=AUTH).json()["status"] == "running":
            assert time.monotonic() < deadline
            time.sleep(0.02)
        return client, sns

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def start_job(client: TestClient, ip: str = "203.0.113.7") -> dict[str, Any]:
    response = client.post(
        "/v1/search",
        json={"query": "osmosis plant", "limit": 50, "start_analysis": True},
        headers={"Idempotency-Key": str(uuid.uuid4()), "X-Forwarded-For": ip},
    )
    assert response.status_code == 200, response.text
    return dict(response.json()["analysis_job"])


def register(
    client: TestClient, job: dict[str, Any], token: str = DEVICE_TOKEN, platform: str = "android"
) -> Any:
    return client.put(
        f"/v1/analysis-jobs/{job['job_id']}/notification",
        json={"platform": platform, "native_device_token": token},
        headers={"X-Job-Token": job["job_token"]},
    )


def wait_for(predicate: Any, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition not reached")


def rows(client: TestClient, sql: str) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(client.app.state.container.settings.database_path)
    try:
        return list(conn.execute(sql))
    finally:
        conn.close()


def db_dump(client: TestClient) -> str:
    conn = sqlite3.connect(client.app.state.container.settings.database_path)
    parts = [
        repr(row)
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        for row in conn.execute(f'SELECT * FROM "{table}"')
    ]
    conn.close()
    return "\n".join(parts)


def test_register_stores_only_digest_and_delivers_minimal_push(
    env: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    client, sns = env()
    job = start_job(client)
    result = register(client, job)
    assert result.status_code == 200, result.text
    expires = result.json()["expires_at"]
    assert expires <= (utcnow() + timedelta(hours=24, seconds=5)).isoformat()

    assert len(sns.endpoints) == 1
    ((arn, attrs),) = sns.endpoints.items()
    assert attrs["Token"] == DEVICE_TOKEN and ":endpoint/GCM/onbusiness-gem-android/" in arn
    targets = rows(client, "SELECT platform, token_hmac, sns_endpoint_arn, enabled FROM push_targets")
    assert targets == [("android", targets[0][1], arn, 1)]
    assert DEVICE_TOKEN not in db_dump(client)

    wait_for(lambda: len(sns.published) == 1)
    endpoint, message, attributes = sns.published[0]
    assert endpoint == arn
    payload = json.loads(message)
    fcm = json.loads(payload["GCM"])["fcmV1Message"]["message"]
    assert fcm["notification"] == {"title": TITLE, "body": BODY}
    assert fcm["data"] == {"job_id": job["job_id"], "url": f"onbusinessgem://analysis/{job['job_id']}"}
    apns = json.loads(payload["APNS"])
    assert apns["aps"]["alert"] == {
        "title": "Tender analysis ready",
        "body": "Open the app to see your best matches.",
    }
    assert apns["job_id"] == job["job_id"]
    assert attributes["AWS.SNS.MOBILE.APNS.PUSH_TYPE"]["StringValue"] == "alert"
    assert job["job_token"] not in message and "osmosis" not in message.lower()

    # Delivered links are deleted; the push target is then purged with its SNS endpoint.
    # The background thread returns from publish before committing the link deletion.
    wait_for(lambda: rows(client, "SELECT * FROM job_push_targets") == [])
    client.app.state.container.notifications.purge_expired()
    assert rows(client, "SELECT * FROM push_targets") == [] and sns.endpoints == {}

    logs = "\n".join(r.getMessage() + repr(r.__dict__) for r in caplog.records)
    assert DEVICE_TOKEN not in logs and job["job_token"] not in logs


def test_reconciliation_reuses_updates_and_recreates_endpoints(env: Any) -> None:
    client, sns = env(worker=False)
    job = start_job(client)
    assert register(client, job).status_code == 200
    (arn,) = sns.endpoints

    # Same token again: GetEndpointAttributes only, no second CreatePlatformEndpoint.
    sns.calls.clear()
    assert register(client, job).status_code == 200
    assert [c[0] for c in sns.calls] == ["get"]

    # SNS disabled the endpoint (for example after an APNs feedback): re-enable it.
    sns.endpoints[arn]["Enabled"] = "false"
    sns.calls.clear()
    assert register(client, job).status_code == 200
    assert [c[0] for c in sns.calls] == ["get", "set"] and sns.endpoints[arn]["Enabled"] == "true"

    # The endpoint was deleted out of band: recreate it.
    del sns.endpoints[arn]
    sns.calls.clear()
    assert register(client, job).status_code == 200
    assert [c[0] for c in sns.calls] == ["get", "create", "get"]
    (new_arn,) = sns.endpoints
    assert rows(client, "SELECT sns_endpoint_arn FROM push_targets") == [(new_arn,)]

    # A rotated device token is a different target (new digest) with its own endpoint.
    assert register(client, job, token=ROTATED_TOKEN).status_code == 200
    assert len(sns.endpoints) == 2
    assert len(rows(client, "SELECT * FROM push_targets")) == 2


def test_disabled_endpoint_on_delivery_requires_fresh_registration(env: Any) -> None:
    class DisableBeforeDelivery(FakeSns):
        def publish(self, endpoint_arn: str, message: str, attributes: dict[str, Any]) -> str:
            # Reproduce the provider disabling the endpoint *before* this delivery,
            # even if the worker starts before the registration HTTP response arrives.
            self.endpoints[endpoint_arn]["Enabled"] = "false"
            return super().publish(endpoint_arn, message, attributes)

    sns = DisableBeforeDelivery()
    client, _ = env(sns)
    job = start_job(client)
    assert register(client, job).status_code == 200
    wait_for(lambda: any(action == "publish" for action, _ in sns.calls))
    wait_for(lambda: rows(client, "SELECT * FROM push_targets") == [])
    (arn,) = [value for action, value in sns.calls if action == "publish"]
    assert ("delete", arn) in sns.calls and sns.published == [] and arn not in sns.endpoints
    state = client.get(f"/v1/analysis-jobs/{job['job_id']}", headers={"X-Job-Token": job["job_token"]})
    assert state.json()["status"] == "batch_ready"


def test_transient_failures_retry_then_give_up_without_failing_analysis(env: Any) -> None:
    sns = FakeSns()
    sns.fail_publish = [PushError("sns_throttled", retryable=True)] * 5
    client, _ = env(sns)
    container = client.app.state.container
    container.notifications._last_scan = -1e9
    job = start_job(client)
    assert register(client, job).status_code == 200
    wait_for(lambda: sum(1 for c in sns.calls if c[0] == "publish") >= 1)
    for _ in range(3):
        container.notifications._due = True
        time.sleep(0.2)
    wait_for(lambda: rows(client, "SELECT * FROM job_push_targets") == [])
    assert sum(1 for c in sns.calls if c[0] == "publish") == 3
    state = client.get(f"/v1/analysis-jobs/{job['job_id']}", headers={"X-Job-Token": job["job_token"]})
    assert state.json()["status"] == "batch_ready"


def test_delete_removes_link_and_unreferenced_endpoint(env: Any) -> None:
    client, sns = env(worker=False)
    first = start_job(client, ip="203.0.113.1")
    second = start_job(client, ip="203.0.113.2")
    assert register(client, first).status_code == 200
    assert register(client, second).status_code == 200
    assert len(sns.endpoints) == 1

    response = client.delete(
        f"/v1/analysis-jobs/{first['job_id']}/notification", headers={"X-Job-Token": first["job_token"]}
    )
    assert response.status_code == 204
    assert len(sns.endpoints) == 1, "still referenced by the second job"
    client.delete(
        f"/v1/analysis-jobs/{second['job_id']}/notification", headers={"X-Job-Token": second["job_token"]}
    )
    assert sns.endpoints == {} and rows(client, "SELECT * FROM push_targets") == []


def test_expiry_within_24_hours_and_job_expiry_remove_push_state(env: Any) -> None:
    client, sns = env(worker=False)
    container = client.app.state.container
    job = start_job(client)
    assert register(client, job).status_code == 200
    assert container.notifications.purge_expired(utcnow() + timedelta(hours=23)) == 0
    assert container.notifications.purge_expired(utcnow() + timedelta(hours=24, minutes=1)) == 1
    assert sns.endpoints == {} and rows(client, "SELECT * FROM push_targets") == []

    again = start_job(client, ip="203.0.113.99")
    assert register(client, again).status_code == 200
    container.jobs.expire(utcnow() + timedelta(hours=25))
    assert rows(client, "SELECT * FROM job_push_targets") == []
    container.notifications.purge_expired()
    assert sns.endpoints == {}
    gone = register(client, again)
    assert gone.status_code == 410 and gone.json()["error"]["code"] == "job_expired"


def test_registration_errors(env: Any, tmp_path: Path) -> None:
    client, _ = env(worker=False)
    job = start_job(client)
    wrong = client.put(
        f"/v1/analysis-jobs/{job['job_id']}/notification",
        json={"platform": "android", "native_device_token": DEVICE_TOKEN},
        headers={"X-Job-Token": "wrong-token"},
    )
    assert wrong.status_code == 404
    assert register(client, job, platform="windows").status_code == 422
    assert register(client, job, token="short").status_code == 422


def test_push_unavailable_without_platform_application(env: Any) -> None:
    client, sns = env(worker=False, sns_ios_production_platform_application_arn=None)
    job = start_job(client)
    response = register(client, job, platform="ios")
    assert response.status_code == 503 and response.json()["error"]["code"] == "push_unavailable"
    assert sns.calls == []


class _ClientError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.response = {"Error": {"Code": code, "Message": message}}


def test_sns_error_classification() -> None:
    exists = classify(
        _ClientError(
            "InvalidParameter",
            "Invalid parameter: Token Reason: Endpoint arn:aws:sns:ap-south-1:1:endpoint/GCM/app/abc already exists "
            "with the same Token, but different attributes.",
        )
    )
    assert exists.code == "endpoint_exists" and getattr(exists, "arn", "").endswith("/abc")
    assert classify(_ClientError("EndpointDisabled", "Endpoint is disabled")).endpoint_gone
    assert classify(_ClientError("NotFound", "Endpoint does not exist")).code == "sns_notfound"
    assert classify(_ClientError("InvalidParameter", "Invalid token")).endpoint_gone
    assert classify(_ClientError("Throttled", "Rate exceeded")).retryable
    assert not classify(_ClientError("AuthorizationError", "no")).retryable
