"""Structured JSON logging with redaction.

Callers must log only bid numbers, stages, durations, stable error codes and
retry state. The redaction filter is a second line of defence: it masks known
sensitive keys and token-like strings even if a caller makes a mistake.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
import uuid
from datetime import UTC, datetime
from typing import Any

correlation_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("correlation_id", default=None)

SENSITIVE_KEYS = {
    "authorization",
    "cookie",
    "set-cookie",
    "x-job-token",
    "job_token",
    "native_device_token",
    "device_token",
    "token",
    "query",
    "preferences",
    "capabilities",
    "service_states",
    "body",
    "payload",
    "message_body",
    "ip",
    "client_ip",
    "idempotency-key",
}

_BEARER = re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+")
_LONG_SECRET = re.compile(r"\b[A-Za-z0-9_\-]{43,}\b")
_JWT = re.compile(r"eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+")


def redact_text(text: str) -> str:
    text = _JWT.sub("[REDACTED]", text)
    text = _BEARER.sub("Bearer [REDACTED]", text)
    return _LONG_SECRET.sub("[REDACTED]", text)


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if str(k).lower() in SENSITIVE_KEYS else redact(v)) for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


_RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact_text(record.getMessage()),
        }
        cid = correlation_id.get()
        if cid:
            payload["correlation_id"] = cid
        for key, val in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = "[REDACTED]" if key.lower() in SENSITIVE_KEYS else redact(val)
        if record.exc_info and record.exc_info[0] is not None:
            # Exception type only; messages can carry request content.
            payload["exc_type"] = record.exc_info[0].__name__
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for noisy in ("uvicorn.access", "httpx", "httpcore", "botocore", "boto3", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    # Uvicorn's access log includes full request lines; the app logs its own safe line.
    logging.getLogger("uvicorn.access").disabled = True


def new_correlation_id() -> str:
    return uuid.uuid4().hex
