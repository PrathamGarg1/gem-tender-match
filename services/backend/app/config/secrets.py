"""Resolve application HMAC secrets.

Deployed environments reference Secrets Manager ARNs. The EC2 role may read
only these application secrets, never push-provider credentials.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from app.config.settings import Settings


class SecretConfigurationError(RuntimeError):
    pass


@dataclass(frozen=True)
class HmacKey:
    version: str
    secret: bytes


@dataclass(frozen=True)
class AppSecrets:
    job_token_current: HmacKey
    job_token_previous: HmacKey | None
    request_current: HmacKey


def _client(region: str) -> Any:
    import boto3

    return boto3.client("secretsmanager", region_name=region)


def _read_secret(arn: str, region: str, stage: str = "AWSCURRENT") -> str | None:
    """Return the secret string at a version stage, or None if no version has that stage."""
    client = _client(region)
    try:
        value = client.get_secret_value(SecretId=arn, VersionStage=stage)
    except client.exceptions.ResourceNotFoundException:
        if stage == "AWSCURRENT":
            raise
        return None
    raw = value.get("SecretString")
    if not isinstance(raw, str) or not raw:
        raise SecretConfigurationError("secret has no string value")
    # Accept either a raw string or {"value": "..."} JSON.
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("value"), str):
            return str(parsed["value"])
    except json.JSONDecodeError:
        pass
    return raw


def _key(_label: str, value: str) -> HmacKey:
    encoded = value.encode("utf-8")
    if len(encoded) < 32:
        raise SecretConfigurationError("HMAC secrets must be at least 32 bytes")
    # The version is a non-reversible key fingerprint so rotation needs no extra state.
    fingerprint = hashlib.sha256(b"onbusiness-key-id:" + encoded).hexdigest()[:10]
    return HmacKey(version=fingerprint, secret=encoded)


def _required(arn: str, region: str) -> str:
    value = _read_secret(arn, region)
    if value is None:
        raise SecretConfigurationError("secret has no current version")
    return value


def load_secrets(settings: Settings) -> AppSecrets:
    if settings.job_token_hmac_secret_arn and settings.request_hmac_secret_arn:
        region = settings.aws_primary_region
        current_arn = settings.job_token_hmac_secret_arn
        current = _key("k1", _required(current_arn, region))
        # Rotation is `put-secret-value` on the same secret: the replaced value moves to
        # AWSPREVIOUS and keeps verifying job tokens issued before the restart.
        previous_arn = settings.job_token_previous_hmac_secret_arn
        previous_value = (
            _required(previous_arn, region)
            if previous_arn
            else _read_secret(current_arn, region, "AWSPREVIOUS")
        )
        previous = _key("k0", previous_value) if previous_value else None
        if previous is not None and previous.version == current.version:
            previous = None
        request = _key("r1", _required(settings.request_hmac_secret_arn, region))
        return AppSecrets(current, previous, request)

    if not settings.is_local:
        raise SecretConfigurationError("HMAC secret ARNs are required outside local and test")
    if not settings.job_token_hmac_secret or not settings.request_hmac_secret:
        raise SecretConfigurationError(
            "set JOB_TOKEN_HMAC_SECRET and REQUEST_HMAC_SECRET for local development"
        )
    previous_local = (
        _key("k0", settings.job_token_previous_hmac_secret)
        if settings.job_token_previous_hmac_secret
        else None
    )
    return AppSecrets(
        _key("k1", settings.job_token_hmac_secret),
        previous_local,
        _key("r1", settings.request_hmac_secret),
    )
