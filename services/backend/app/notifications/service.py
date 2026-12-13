"""Anonymous "analysis ready" push through SNS platform endpoints.

Raw device tokens live only in memory for the duration of one registration
call. The database keeps an HMAC digest, the SNS endpoint ARN, the job link and
an expiry no later than 24 hours after registration.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from app.api.errors import ApiException
from app.api.models import NotificationRegistration, NotificationRegistrationResult
from app.db.database import iso, parse_iso, utcnow
from app.notifications.gateway import EndpointExists, PushError, PushGateway

if TYPE_CHECKING:
    from app.container import Container

log = logging.getLogger(__name__)

TARGET_TTL = timedelta(hours=24)
TITLE = "Tender analysis ready"
BODY = "Open the app to see your best matches."
CHANNEL_ID = "analysis-ready"
MAX_DELIVERY_ATTEMPTS = 3
RETRY_SCAN_S = 30.0


def push_message(job_id: str, deep_link: str) -> tuple[str, dict[str, Any]]:
    """SNS JSON message for FCM HTTP v1 and APNs. Only job_id and the deep link travel."""
    data = {"job_id": job_id, "url": deep_link}
    fcm = {
        "fcmV1Message": {
            "message": {
                "notification": {"title": TITLE, "body": BODY},
                "data": data,
                "android": {"priority": "high", "notification": {"channel_id": CHANNEL_ID}},
            }
        }
    }
    apns = {"aps": {"alert": {"title": TITLE, "body": BODY}, "sound": "default"}, "body": data, **data}
    message = {
        "default": f"{TITLE}. {BODY}",
        "GCM": json.dumps(fcm, separators=(",", ":")),
        "APNS": json.dumps(apns, separators=(",", ":")),
        "APNS_SANDBOX": json.dumps(apns, separators=(",", ":")),
    }
    attributes = {
        "AWS.SNS.MOBILE.APNS.PUSH_TYPE": {"DataType": "String", "StringValue": "alert"},
        "AWS.SNS.MOBILE.APNS.PRIORITY": {"DataType": "String", "StringValue": "10"},
        "AWS.SNS.MOBILE.APNS_SANDBOX.PUSH_TYPE": {"DataType": "String", "StringValue": "alert"},
        "AWS.SNS.MOBILE.APNS.TTL": {"DataType": "String", "StringValue": "86400"},
        "AWS.SNS.MOBILE.FCM.TTL": {"DataType": "String", "StringValue": "86400"},
    }
    return json.dumps(message, separators=(",", ":")), attributes


class NotificationService:
    def __init__(self, container: Container, gateway: PushGateway) -> None:
        self.c = container
        self.gateway = gateway
        self._due = True
        self._last_scan = 0.0
        self._attempts: dict[tuple[str, str], int] = {}

    def application_arn(self, platform: str) -> str | None:
        s = self.c.settings
        return {
            "android": s.sns_android_platform_application_arn,
            "ios": s.sns_ios_production_platform_application_arn,
            "ios_sandbox": s.sns_ios_sandbox_platform_application_arn,
        }.get(platform)

    # Registration --------------------------------------------------------------

    def _reconcile(self, application_arn: str, endpoint_arn: str | None, token: str) -> str:
        """AWS-recommended create / get / recreate / update sequence."""
        if endpoint_arn is None:
            endpoint_arn = self._create(application_arn, token)
        attributes = self.gateway.get_endpoint_attributes(endpoint_arn)
        if attributes is None:
            endpoint_arn = self._create(application_arn, token)
            attributes = self.gateway.get_endpoint_attributes(endpoint_arn) or {}
        if attributes.get("Token") != token or attributes.get("Enabled", "true").lower() != "true":
            self.gateway.set_endpoint_attributes(endpoint_arn, {"Token": token, "Enabled": "true"})
        return endpoint_arn

    def _create(self, application_arn: str, token: str) -> str:
        try:
            return self.gateway.create_platform_endpoint(application_arn, token)
        except EndpointExists as exists:
            return exists.arn

    def register(
        self, job_id: str, job_token: str | None, registration: NotificationRegistration
    ) -> NotificationRegistrationResult:
        assert self.c.jobs is not None
        job = self.c.jobs.authorize(job_id, job_token)
        application_arn = self.application_arn(registration.platform)
        if self.c.settings.push_provider == "disabled" or not application_arn:
            raise ApiException(503, "push_unavailable", "Notifications are not available right now.")
        token = registration.native_device_token
        digest = self.c.hasher.device_token_hmac(registration.platform, token)
        now = utcnow()
        expires = min(now + TARGET_TTL, parse_iso(job["expires_at"]))
        with self.c.db.read() as conn:
            existing = conn.execute(
                "SELECT target_id, sns_endpoint_arn FROM push_targets WHERE token_hmac = ?", (digest,)
            ).fetchone()
        try:
            endpoint_arn = self._reconcile(
                application_arn, existing["sns_endpoint_arn"] if existing else None, token
            )
        except PushError as err:
            log.warning("push registration failed", extra={"error_code": err.code})
            raise ApiException(
                503, "push_unavailable", "Notifications are not available right now.", retryable=True
            ) from None
        target_id = existing["target_id"] if existing else str(uuid.uuid4())
        with self.c.db.write() as conn:
            conn.execute(
                "INSERT INTO push_targets (target_id, platform, token_hmac, sns_endpoint_arn, enabled, expires_at, "
                "created_at, last_reconciled_at) VALUES (?, ?, ?, ?, 1, ?, ?, ?) "
                "ON CONFLICT(token_hmac) DO UPDATE SET sns_endpoint_arn = excluded.sns_endpoint_arn, enabled = 1, "
                "expires_at = excluded.expires_at, last_reconciled_at = excluded.last_reconciled_at",
                (target_id, registration.platform, digest, endpoint_arn, iso(expires), iso(now), iso(now)),
            )
            conn.execute(
                "INSERT INTO job_push_targets (job_id, target_id, notified_at) VALUES (?, ?, NULL) "
                "ON CONFLICT(job_id, target_id) DO UPDATE SET notified_at = NULL",
                (job_id, target_id),
            )
        self._due = True
        log.info("push target registered", extra={"job_id": job_id, "platform": registration.platform})
        return NotificationRegistrationResult(registered=True, expires_at=expires)

    def unregister(self, job_id: str, job_token: str | None) -> None:
        assert self.c.jobs is not None
        self.c.jobs.authorize(job_id, job_token)
        with self.c.db.write() as conn:
            targets = [
                r["target_id"]
                for r in conn.execute(
                    "SELECT target_id FROM job_push_targets WHERE job_id = ?", (job_id,)
                ).fetchall()
            ]
            conn.execute("DELETE FROM job_push_targets WHERE job_id = ?", (job_id,))
        self._delete_unreferenced(targets)
        log.info("push target unregistered", extra={"job_id": job_id})

    def _delete_unreferenced(self, target_ids: list[str]) -> None:
        """Delete targets that no unexpired job references, and their SNS endpoints."""
        for target_id in target_ids:
            with self.c.db.read() as conn:
                row = conn.execute(
                    "SELECT t.sns_endpoint_arn, (SELECT COUNT(*) FROM job_push_targets l JOIN analysis_jobs j "
                    "ON j.job_id = l.job_id WHERE l.target_id = t.target_id AND j.status != 'expired') AS refs "
                    "FROM push_targets t WHERE t.target_id = ?",
                    (target_id,),
                ).fetchone()
            if row is None or row["refs"] > 0:
                continue
            self._delete_target(target_id, row["sns_endpoint_arn"])

    def _delete_target(self, target_id: str, endpoint_arn: str | None) -> None:
        if endpoint_arn:
            try:
                self.gateway.delete_endpoint(endpoint_arn)
            except PushError as err:
                log.warning("push endpoint delete failed", extra={"error_code": err.code})
        with self.c.db.write() as conn:
            conn.execute("DELETE FROM push_targets WHERE target_id = ?", (target_id,))

    # Delivery -----------------------------------------------------------------

    def batch_ready(self, job_id: str) -> None:
        """Called when a job batch becomes ready; the worker delivers on its next pass."""
        self._due = True

    def due_links(self) -> list[Any]:
        now = iso(utcnow())
        with self.c.db.read() as conn:
            return conn.execute(
                "SELECT l.job_id, l.target_id, t.sns_endpoint_arn FROM job_push_targets l "
                "JOIN push_targets t ON t.target_id = l.target_id "
                "JOIN analysis_jobs j ON j.job_id = l.job_id "
                "WHERE l.notified_at IS NULL AND t.enabled = 1 AND t.expires_at > ? "
                "AND t.sns_endpoint_arn IS NOT NULL AND j.status IN ('batch_ready', 'complete') "
                "AND j.expires_at > ?",
                (now, now),
            ).fetchall()

    async def deliver_due(self, now_monotonic: float | None = None) -> int:
        """Publish pending "analysis ready" pushes. Failures never affect the analysis."""
        loop_now = now_monotonic if now_monotonic is not None else asyncio.get_running_loop().time()
        if not self._due and loop_now - self._last_scan < RETRY_SCAN_S:
            return 0
        self._due = False
        self._last_scan = loop_now
        sent = 0
        for link in self.due_links():
            sent += await asyncio.to_thread(
                self._deliver, link["job_id"], link["target_id"], link["sns_endpoint_arn"]
            )
        return sent

    def _deliver(self, job_id: str, target_id: str, endpoint_arn: str) -> int:
        scheme = self.c.settings.mobile_deep_link_scheme
        message, attributes = push_message(job_id, f"{scheme}://analysis/{job_id}")
        key = (job_id, target_id)
        try:
            self.gateway.publish(endpoint_arn, message, attributes)
        except PushError as err:
            log.warning("push delivery failed", extra={"job_id": job_id, "error_code": err.code})
            if err.endpoint_gone:
                self._disable(target_id, endpoint_arn)
                return 0
            attempts = self._attempts.get(key, 0) + 1
            self._attempts[key] = attempts
            if attempts >= MAX_DELIVERY_ATTEMPTS:
                self._attempts.pop(key, None)
                self._drop_link(job_id, target_id)
            return 0
        self._attempts.pop(key, None)
        self._drop_link(job_id, target_id)
        log.info("push delivered", extra={"job_id": job_id})
        return 1

    def _drop_link(self, job_id: str, target_id: str) -> None:
        with self.c.db.write() as conn:
            conn.execute(
                "DELETE FROM job_push_targets WHERE job_id = ? AND target_id = ?", (job_id, target_id)
            )

    def _disable(self, target_id: str, endpoint_arn: str) -> None:
        """Invalid token or disabled endpoint: forget it; the device must register again."""
        with self.c.db.write() as conn:
            conn.execute("DELETE FROM job_push_targets WHERE target_id = ?", (target_id,))
        self._delete_target(target_id, endpoint_arn)

    # Retention ------------------------------------------------------------------

    def purge_expired(self, now: datetime | None = None) -> int:
        cutoff = iso(now or utcnow())
        with self.c.db.read() as conn:
            rows = conn.execute(
                "SELECT target_id, sns_endpoint_arn FROM push_targets WHERE expires_at <= ? OR enabled = 0 "
                "OR NOT EXISTS (SELECT 1 FROM job_push_targets l JOIN analysis_jobs j ON j.job_id = l.job_id "
                "WHERE l.target_id = push_targets.target_id AND j.status != 'expired')",
                (cutoff,),
            ).fetchall()
        for row in rows:
            self._delete_target(row["target_id"], row["sns_endpoint_arn"])
        if rows:
            log.info("push targets purged", extra={"count": len(rows)})
        return len(rows)
