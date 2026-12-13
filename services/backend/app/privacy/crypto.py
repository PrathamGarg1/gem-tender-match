"""Keyed digests for job tokens, idempotency keys, request bodies, device tokens and IPs.

Raw secrets are never stored. Digests carry the key fingerprint so a previous
key can still verify tokens during a rotation overlap of at most 48 hours.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime
from typing import Any

from app.config.secrets import AppSecrets, HmacKey


def new_job_token() -> str:
    """Return a URL-safe 256-bit secret."""
    return secrets.token_urlsafe(32)


def _digest(key: HmacKey, purpose: str, value: str | bytes) -> str:
    data = value.encode("utf-8") if isinstance(value, str) else value
    mac = hmac.new(key.secret, purpose.encode("utf-8") + b"\x00" + data, hashlib.sha256)
    return f"{key.version}:{mac.hexdigest()}"


class Hasher:
    def __init__(self, app_secrets: AppSecrets) -> None:
        self._secrets = app_secrets

    def job_token_digest(self, token: str) -> str:
        return _digest(self._secrets.job_token_current, "job-token", token)

    def verify_job_token(self, token: str, stored: str) -> bool:
        version, _, _ = stored.partition(":")
        for key in (self._secrets.job_token_current, self._secrets.job_token_previous):
            if key is not None and key.version == version:
                return hmac.compare_digest(_digest(key, "job-token", token), stored)
        return False

    def idempotency_key_digest(self, scope: str, key: str) -> str:
        return _digest(self._secrets.request_current, f"idem-key:{scope}", key)

    def request_digest(self, scope: str, canonical: dict[str, Any]) -> str:
        body = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return _digest(self._secrets.request_current, f"request:{scope}", body)

    def device_token_hmac(self, platform: str, token: str) -> str:
        return _digest(self._secrets.request_current, f"device:{platform}", token)

    def ip_bucket(self, ip: str, now: datetime | None = None) -> str:
        """Daily rotating in-memory key for rate limiting. Never logged or persisted."""
        day = (now or datetime.now(UTC)).strftime("%Y-%m-%d")
        return _digest(self._secrets.request_current, f"ip:{day}", ip)
