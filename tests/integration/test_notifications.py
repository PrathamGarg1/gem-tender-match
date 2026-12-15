"""Gate 6: anonymous push registration, SNS reconciliation, delivery and expiry with a fake SNS."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fakes.fake_gem import FakeGemState, make_doc
from fakes.tenders import publish_tender_pdf, ranking_reply, routing_model_reply
from fastapi.testclient import TestClient
from fixtures_common import fake_gem_overrides
from support import SNS_APPS, FakeSns, ScriptedModel, admin_settings, admin_token

from app.db.database import iso, utcnow
from app.notifications.gateway import PushError, classify
from app.notifications.service import BODY, TITLE, NotificationService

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
    assert fcm["android"]["notification"] == {
        "channel_id": "analysis-ready",
        "sound": "default",
        "tag": job["job_id"],
    }
    assert fcm["android"]["priority"] == "high"
    assert fcm["android"]["ttl"] == attributes["AWS.SNS.MOBILE.FCM.TTL"]["StringValue"] + "s"
    apns = json.loads(payload["APNS"])
    assert apns["aps"]["alert"] == {
        "title": "Tender checks ready",
        "body": "Open OnBusiness to compare your matches.",
    }
    assert apns["job_id"] == job["job_id"]
    # SNS validates the whole list, including attributes for other platforms.
    # APNS_SANDBOX.PUSH_TYPE is reserved but unsupported and rejects Android sends.
    assert set(attributes) == {
        "AWS.SNS.MOBILE.APNS.PUSH_TYPE",
        "AWS.SNS.MOBILE.APNS.PRIORITY",
        "AWS.SNS.MOBILE.APNS.TTL",
        "AWS.SNS.MOBILE.APNS_SANDBOX.TTL",
        "AWS.SNS.MOBILE.FCM.TTL",
    }
    assert attributes["AWS.SNS.MOBILE.APNS.PUSH_TYPE"]["StringValue"] == "alert"
    assert job["job_token"] not in message and "osmosis" not in message.lower()

    # Delivered links are deleted; the push target is then purged with its SNS endpoint.
    # The background thread returns from publish before committing the link deletion.
    wait_for(lambda: rows(client, "SELECT * FROM job_push_targets") == [])
    client.app.state.container.notifications.purge_expired()
    assert rows(client, "SELECT * FROM push_targets") == [] and sns.endpoints == {}

    logs = "\n".join(r.getMessage() + repr(r.__dict__) for r in caplog.records)
    assert DEVICE_TOKEN not in logs and job["job_token"] not in logs


def test_repeated_put_after_delivery_and_endpoint_purge_is_idempotent_per_batch(env: Any) -> None:
    client, sns = env(worker=False)
    job = start_job(client)
    c = client.app.state.container
    with c.db.write() as conn:
        conn.execute(
            "UPDATE analysis_jobs SET status='batch_ready', expires_at=? WHERE job_id=?",
            (iso(utcnow() + timedelta(minutes=5)), job["job_id"]),
        )
    assert register(client, job).status_code == 200
    assert c.notifications._deliver(c.notifications.due_links()[0]) == 1
    fcm = json.loads(json.loads(sns.published[0][1])["GCM"])["fcmV1Message"]["message"]
    assert 0 < int(fcm["android"]["ttl"].rstrip("s")) <= 300
    c.notifications.purge_expired()
    assert not sns.endpoints
    # Simulate a lost HTTP acknowledgement, including a worker restart.
    c.notifications = NotificationService(c, sns)
    assert register(client, job).json()["registered"]
    assert not c.notifications.due_links() and not sns.endpoints
    assert len(sns.published) == 1
    with c.db.write() as conn:
        conn.execute("UPDATE analysis_jobs SET current_batch_end=current_batch_end+1")
    assert register(client, job).status_code == 200
    assert c.notifications._deliver(c.notifications.due_links()[0]) == 1
    assert len(sns.published) == 2
    assert DEVICE_TOKEN not in db_dump(client)
    c.jobs.expire(utcnow() + timedelta(minutes=6))
    assert rows(client, "SELECT * FROM idempotency_keys WHERE endpoint_scope='analysis-ready-push'") == []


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


def test_concurrent_jobs_share_one_device_without_losing_a_registration(env: Any) -> None:
    class SlowRegistration(FakeSns):
        def get_endpoint_attributes(self, endpoint_arn: str) -> dict[str, str] | None:
            time.sleep(0.1)  # both submissions overlap the first SNS round trip
            return super().get_endpoint_attributes(endpoint_arn)

    client, sns = env(SlowRegistration(), worker=False)
    jobs = [start_job(client, ip=f"203.0.113.{i}") for i in (1, 2)]
    start = threading.Barrier(2)

    def submit(job: dict[str, Any]) -> int:
        start.wait(timeout=5)
        return int(register(client, job).status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(submit, jobs)) == [200, 200]
    assert len(sns.endpoints) == 1
    assert rows(client, "SELECT COUNT(*), COUNT(DISTINCT target_id) FROM job_push_targets") == [(2, 1)]


def test_rejoining_older_job_does_not_expire_newer_notification(env: Any) -> None:
    client, _ = env(worker=False)
    older = start_job(client, ip="203.0.113.1")
    newer = start_job(client, ip="203.0.113.2")
    now = utcnow()
    with client.app.state.container.db.write() as conn:
        conn.execute(
            "UPDATE analysis_jobs SET expires_at=? WHERE job_id=?",
            (iso(now + timedelta(hours=1)), older["job_id"]),
        )
    assert register(client, newer).status_code == 200
    assert register(client, older).status_code == 200
    assert client.app.state.container.notifications.purge_expired(now + timedelta(hours=2)) == 0
    assert rows(client, "SELECT COUNT(*) FROM job_push_targets") == [(2,)]


def test_opt_out_after_scan_prevents_dispatch_even_when_device_is_shared(env: Any) -> None:
    client, sns = env(worker=False)
    first = start_job(client, ip="203.0.113.1")
    second = start_job(client, ip="203.0.113.2")
    for job in (first, second):
        assert register(client, job).status_code == 200
    container = client.app.state.container
    with container.db.write() as conn:
        conn.execute("UPDATE analysis_jobs SET status='batch_ready'")
    service = container.notifications
    pending = {link["job_id"]: link for link in service.due_links()}
    assert len(pending) == 2
    service.unregister(first["job_id"], first["job_token"])
    for job, expected in ((first, 0), (second, 1)):
        link = pending[job["job_id"]]
        assert service._deliver(link) == expected
    assert len(sns.published) == 1 and second["job_id"] in sns.published[0][1]


def test_transient_delete_disables_immediately_then_retries_without_extending_expiry(env: Any) -> None:
    class FailedDelete(FakeSns):
        unavailable = True

        def delete_endpoint(self, endpoint_arn: str) -> None:
            if self.unavailable:
                raise PushError("sns_throttled", retryable=True)
            super().delete_endpoint(endpoint_arn)

    gateway = FailedDelete()
    client, _ = env(gateway, worker=False)
    service = client.app.state.container.notifications
    job = start_job(client)
    assert register(client, job).status_code == 200
    expiry = rows(client, "SELECT expires_at FROM push_targets")[0][0]
    service.unregister(job["job_id"], job["job_token"])
    assert rows(client, "SELECT enabled, expires_at FROM push_targets") == [(0, expiry)]
    assert rows(client, "SELECT * FROM job_push_targets") == [] and service.due_links() == []
    gateway.unavailable = False
    assert service.purge_expired() == 1
    assert gateway.endpoints == {}

    gateway.unavailable = True
    assert register(client, job).status_code == 200
    service.unregister(job["job_id"], job["job_token"])
    assert service.purge_expired(utcnow() + timedelta(hours=25)) == 1
    assert rows(client, "SELECT * FROM push_targets") == []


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
