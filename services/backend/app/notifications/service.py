"""Anonymous "analysis ready" push through SNS platform endpoints.

Raw device tokens live only in memory for the duration of one registration
call. The database keeps an HMAC digest, the SNS endpoint ARN, the job link and
an expiry no later than 24 hours after registration.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from app.api.errors import ApiException
from app.api.models import NotificationRegistration, NotificationRegistrationResult
from app.db.database import iso, parse_iso, utcnow
from app.notifications.gateway import EndpointExists, PushError, PushGateway

if TYPE_CHECKING:
    from _thread import LockType
    from sqlite3 import Row

    from app.container import Container

log = logging.getLogger(__name__)

TARGET_TTL = timedelta(hours=24)
TITLE = "Tender checks ready"
BODY = "Open OnBusiness to compare your matches."
CHANNEL_ID = "analysis-ready"
PUSH_SCOPE = "analysis-ready-push"
MAX_DELIVERY_ATTEMPTS = 3
RETRY_SCAN_S = 30.0
_DUE_LINKS = (
    "SELECT l.job_id, l.target_id, t.sns_endpoint_arn, t.token_hmac, j.current_batch_end, j.expires_at "
    "FROM job_push_targets l "
    "JOIN push_targets t ON t.target_id = l.target_id "
    "JOIN analysis_jobs j ON j.job_id = l.job_id "
    "WHERE l.notified_at IS NULL AND t.enabled = 1 AND t.expires_at > ? "
    "AND t.sns_endpoint_arn IS NOT NULL AND j.status IN ('batch_ready', 'complete') "
    "AND j.expires_at > ?"
)
_PURGE_TARGETS = (
    "SELECT t.target_id, t.token_hmac, t.sns_endpoint_arn FROM push_targets t WHERE "
    "(t.expires_at <= ? OR t.enabled = 0 OR NOT EXISTS "
    "(SELECT 1 FROM job_push_targets l JOIN analysis_jobs j ON j.job_id = l.job_id "
    "WHERE l.target_id = t.target_id AND j.status != 'expired' AND j.expires_at > ?))"
)


def push_message(job_id: str, deep_link: str, ttl: int = 86400) -> tuple[str, dict[str, Any]]:
    """SNS JSON message for FCM HTTP v1 and APNs. Only job_id and the deep link travel."""
    data = {"job_id": job_id, "url": deep_link}
    fcm = {
        "fcmV1Message": {
            "message": {
                "notification": {"title": TITLE, "body": BODY},
                "data": data,
                "android": {
                    "priority": "high",
                    "ttl": f"{ttl}s",
                    "notification": {
                        "channel_id": CHANNEL_ID,
                        "tag": job_id,
                        "sound": "default",
                    },
                },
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
    # SNS validates every reserved attribute even for a direct Android endpoint.
    # APNS.PUSH_TYPE covers sandbox too. Only the TTL has a sandbox-specific name.
    attributes = {
        "AWS.SNS.MOBILE.APNS.PUSH_TYPE": {"DataType": "String", "StringValue": "alert"},
        "AWS.SNS.MOBILE.APNS.PRIORITY": {"DataType": "String", "StringValue": "10"},
        "AWS.SNS.MOBILE.APNS.TTL": {"DataType": "String", "StringValue": str(ttl)},
        "AWS.SNS.MOBILE.APNS_SANDBOX.TTL": {"DataType": "String", "StringValue": str(ttl)},
        "AWS.SNS.MOBILE.FCM.TTL": {"DataType": "String", "StringValue": str(ttl)},
    }
    return json.dumps(message, separators=(",", ":")), attributes


class NotificationService:
    def __init__(self, container: Container, gateway: PushGateway) -> None:
        self.c = container
        self.gateway = gateway
        self._due = True
        self._last_scan = 0.0
        self._attempts: dict[tuple[str, str], int] = {}
        # One API/worker process. Serialize SNS changes for the same device
        # without keeping tokens in memory or holding a DB transaction over I/O.
        self._device_locks = [threading.Lock() for _ in range(128)]

    def _device_lock(self, digest: str) -> LockType:
        return self._device_locks[hash(digest) % len(self._device_locks)]

    def _receipt(self, job_id: str, batch_end: int, digest: str) -> str:
        # A lost PUT response or app restart must not send the same alert twice. Never
        # keep a device address, an SNS endpoint or even a reusable identifier here.
        return self.c.hasher.idempotency_key_digest(PUSH_SCOPE, f"{job_id}:{batch_end}:{digest}")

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
        digest = self.c.hasher.device_token_hmac(registration.platform, registration.native_device_token)
        with self._device_lock(digest):
            return self._register(job_id, job_token, registration, digest)

    def _register(
        self, job_id: str, job_token: str | None, registration: NotificationRegistration, digest: str
    ) -> NotificationRegistrationResult:
        assert self.c.jobs is not None
        job = self.c.jobs.authorize(job_id, job_token)
        application_arn = self.application_arn(registration.platform)
        if self.c.settings.push_provider == "disabled" or not application_arn:
            raise ApiException(503, "push_unavailable", "Notifications are not available right now.")
        token = registration.native_device_token
        now = utcnow()
        expires = min(now + TARGET_TTL, parse_iso(job["expires_at"]))
        with self.c.db.read() as conn:
            receipt = self._receipt(job_id, job["current_batch_end"], digest)
            if conn.execute(
                "SELECT 1 FROM idempotency_keys WHERE endpoint_scope=? AND key_digest=? AND expires_at>?",
                (PUSH_SCOPE, receipt, iso(now)),
            ).fetchone():
                return NotificationRegistrationResult(registered=True, expires_at=expires)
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
                "expires_at = MAX(push_targets.expires_at, excluded.expires_at), "
                "last_reconciled_at = excluded.last_reconciled_at",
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
            targets = conn.execute(
                "SELECT t.target_id, t.token_hmac FROM job_push_targets l "
                "JOIN push_targets t ON t.target_id = l.target_id WHERE l.job_id = ?",
                (job_id,),
            ).fetchall()
            conn.execute("DELETE FROM job_push_targets WHERE job_id = ?", (job_id,))
        for target in targets:
            self._purge_target(target["target_id"], target["token_hmac"], iso(utcnow()))
            self._attempts.pop((job_id, target["target_id"]), None)
        log.info("push target unregistered", extra={"job_id": job_id})

    def _purge_target(self, target_id: str, digest: str, cutoff: str) -> bool:
        """Recheck after taking the lock in case another job just registered the same phone."""
        with self._device_lock(digest):
            with self.c.db.read() as conn:
                row = conn.execute(
                    _PURGE_TARGETS + " AND t.target_id=?", (cutoff, cutoff, target_id)
                ).fetchone()
            if row is None:
                return False
            return self._delete_target(target_id, row["sns_endpoint_arn"], cutoff)

    def _delete_target(self, target_id: str, endpoint_arn: str | None, cutoff: str) -> bool:
        retry = False
        if endpoint_arn:
            try:
                self.gateway.delete_endpoint(endpoint_arn)
            except PushError as err:
                log.warning("push endpoint delete failed", extra={"error_code": err.code})
                retry = err.retryable
        with self.c.db.write() as conn:
            # A transient SNS failure should not strand a live endpoint. Remove
            # delivery permission now and retry cleanup within the original TTL.
            pending = (
                retry
                and conn.execute(
                    "UPDATE push_targets SET enabled = 0 WHERE target_id = ? AND expires_at > ?",
                    (target_id, cutoff),
                ).rowcount
                > 0
            )
            if not pending:
                conn.execute("DELETE FROM push_targets WHERE target_id = ?", (target_id,))
        for key in list(self._attempts):
            if key[1] == target_id:
                self._attempts.pop(key, None)
        return not pending

    # Delivery -----------------------------------------------------------------

    def batch_ready(self, job_id: str) -> None:
        """Called when a job batch becomes ready; the worker delivers on its next pass."""
        self._due = True

    def due_links(self) -> list[Row]:
        now = iso(utcnow())
        with self.c.db.read() as conn:
            return conn.execute(_DUE_LINKS, (now, now)).fetchall()

    async def deliver_due(self, now_monotonic: float | None = None) -> int:
        """Publish pending "analysis ready" pushes. Failures never affect the analysis."""
        loop_now = now_monotonic if now_monotonic is not None else asyncio.get_running_loop().time()
        if not self._due and loop_now - self._last_scan < RETRY_SCAN_S:
            return 0
        self._due = False
        self._last_scan = loop_now
        sent = 0
        for link in self.due_links():
            sent += await asyncio.to_thread(self._deliver, link)
        return sent

    def _deliver(self, link: Row) -> int:
        job_id, target_id, endpoint_arn = link["job_id"], link["target_id"], link["sns_endpoint_arn"]
        with self._device_lock(link["token_hmac"]):
            # A queued delivery can become stale while other devices are being notified.
            now = iso(utcnow())
            with self.c.db.read() as conn:
                due = conn.execute(
                    _DUE_LINKS + " AND l.job_id=? AND l.target_id=? AND t.sns_endpoint_arn=?",
                    (now, now, job_id, target_id, endpoint_arn),
                ).fetchone()
            if due is None:
                return 0
            return self._publish(due)

    def _publish(self, link: Row) -> int:
        job_id, target_id, endpoint_arn = link["job_id"], link["target_id"], link["sns_endpoint_arn"]
        scheme = self.c.settings.mobile_deep_link_scheme
        ttl = int((parse_iso(link["expires_at"]) - utcnow()).total_seconds())
        if ttl < 1:
            return 0
        message, attributes = push_message(job_id, f"{scheme}://analysis/{job_id}", min(ttl, 86400))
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
            if not err.retryable or attempts >= MAX_DELIVERY_ATTEMPTS:
                self._attempts.pop(key, None)
                self._drop_link(job_id, target_id)
            return 0
        self._attempts.pop(key, None)
        receipt = self._receipt(job_id, link["current_batch_end"], link["token_hmac"])
        with self.c.db.write() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO idempotency_keys (key_digest, endpoint_scope, request_hmac_digest, "
                "status, created_at, expires_at) VALUES (?, ?, ?, 'completed', ?, ?)",
                (receipt, PUSH_SCOPE, receipt, iso(utcnow()), link["expires_at"]),
            )
            conn.execute(
                "DELETE FROM job_push_targets WHERE job_id = ? AND target_id = ?", (job_id, target_id)
            )
        log.info("push accepted by SNS", extra={"job_id": job_id})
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
        self._delete_target(target_id, endpoint_arn, iso(utcnow()))

    # Retention ------------------------------------------------------------------

    def purge_expired(self, now: datetime | None = None) -> int:
        cutoff = iso(now or utcnow())
        with self.c.db.read() as conn:
            rows = conn.execute(_PURGE_TARGETS, (cutoff, cutoff)).fetchall()
        count = sum(self._purge_target(row["target_id"], row["token_hmac"], cutoff) for row in rows)
        if count:
            log.info("push targets purged", extra={"count": count})
        return count
