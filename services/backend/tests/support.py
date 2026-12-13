"""Shared test helpers. Test-only; never imported by application code."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from app.config.settings import Settings
from app.search.embedder import Matrix, normalize_rows

REPO_ROOT = Path(__file__).resolve().parents[3]
MODEL_DIR = REPO_ROOT / ".local" / "models" / "bge-small-en-v1.5"


def test_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "test",
        "database_path": tmp_path / "app.db",
        "temp_dir": tmp_path / "tmp",
        "object_store": "local",
        "local_object_store_dir": tmp_path / "objects",
        "job_token_hmac_secret": "test-job-token-secret-0123456789abcdef",
        "request_hmac_secret": "test-request-secret-0123456789abcdefgh",
        "ai_provider": "disabled",
        "push_provider": "disabled",
        "log_level": "WARNING",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


class HashingEmbedder:
    """Deterministic token/trigram hashing embedder used where the real model is not needed."""

    model_id = "test-hashing"
    model_revision = "test"
    dimensions = 384

    def __init__(self, synonyms: dict[str, str] | None = None) -> None:
        self.synonyms = synonyms or {}

    def _vector(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dimensions, dtype=np.float32)
        lowered = text.lower()
        for src, dst in self.synonyms.items():
            lowered = re.sub(rf"\b{re.escape(src)}\b", dst, lowered)
        for token in re.findall(r"[a-z0-9]+", lowered):
            h = int(hashlib.sha1(token.encode()).hexdigest(), 16)
            vec[h % self.dimensions] += 1.0
        if not vec.any():
            vec[0] = 1.0
        return vec

    def embed_documents(self, texts: Sequence[str]) -> Matrix:
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.float32)
        return normalize_rows(np.stack([self._vector(t) for t in texts]))

    def embed_query(self, text: str) -> Matrix:
        return normalize_rows(self._vector(text)[None, :])[0]


def real_model_available() -> bool:
    return (MODEL_DIR / "onbusiness-model-manifest.json").exists()


# Admin JWT helpers -------------------------------------------------------------

_RSA_KEY: Any = None
TEST_POOL_ID = "ap-south-1_TestPool1"
TEST_CLIENT_ID = "test-admin-client"
TEST_ISSUER = f"https://cognito-idp.ap-south-1.amazonaws.com/{TEST_POOL_ID}"


def rsa_key() -> Any:
    global _RSA_KEY
    if _RSA_KEY is None:
        from cryptography.hazmat.primitives.asymmetric import rsa

        _RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return _RSA_KEY


def admin_token(
    *,
    groups: list[str] | None = None,
    token_use: str = "access",
    client_id: str = TEST_CLIENT_ID,
    issuer: str = TEST_ISSUER,
    expires_in: int = 3600,
    key: Any = None,
) -> str:
    import time

    import jwt

    now = int(time.time())
    claims = {
        "sub": "owner-sub",
        "username": "owner",
        "iss": issuer,
        "token_use": token_use,
        "client_id": client_id,
        "iat": now,
        "exp": now + expires_in,
        "cognito:groups": ["admins"] if groups is None else groups,
    }
    return jwt.encode(claims, key or rsa_key(), algorithm="RS256", headers={"kid": "test"})


def admin_verifier(settings: Settings) -> Any:
    from app.api.auth import AdminTokenVerifier

    return AdminTokenVerifier(settings, signing_key_resolver=lambda _token: rsa_key().public_key())


def admin_settings(tmp_path: Path, **overrides: Any) -> Settings:
    return test_settings(
        tmp_path, cognito_user_pool_id=TEST_POOL_ID, cognito_app_client_id=TEST_CLIENT_ID, **overrides
    )


class ScriptedModel:
    """Fake ModelClient. Each reply is a string, a callable(system, user) -> str, or an exception."""

    def __init__(self, *replies: Any, stop_reason: str = "end_turn", model_id: str = "fake-model") -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, str, int]] = []
        self.stop_reason = stop_reason
        self.model_id = model_id

    async def converse(self, system: str, user: str, *, max_tokens: int) -> Any:
        from app.ai.bedrock import ModelResponse

        self.calls.append((system, user, max_tokens))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, BaseException):
            raise reply
        stop = self.stop_reason
        if isinstance(reply, tuple):
            reply, stop = reply
        text = reply(system, user) if callable(reply) else reply
        return ModelResponse(
            text=text,
            input_tokens=1000,
            output_tokens=200,
            stop_reason=stop,
            model_id=self.model_id,
            duration_ms=5,
        )


# SNS fake ----------------------------------------------------------------------


class FakeSns:
    """In-memory SNS mobile push with the real lifecycle semantics used by the app."""

    def __init__(self) -> None:
        self.endpoints: dict[str, dict[str, str]] = {}
        self.published: list[tuple[str, str, dict[str, Any]]] = []
        self.calls: list[tuple[str, str]] = []
        self.fail_publish: list[Exception] = []
        self._n = 0

    def _arn(self, application_arn: str) -> str:
        self._n += 1
        app = application_arn.split(":app/", 1)[1]
        return f"arn:aws:sns:ap-south-1:123456789012:endpoint/{app}/{self._n:08d}"

    def create_platform_endpoint(self, application_arn: str, token: str) -> str:
        from app.notifications.gateway import EndpointExists

        self.calls.append(("create", application_arn))
        for arn, attrs in self.endpoints.items():
            if attrs["Token"] == token and attrs["App"] == application_arn:
                if attrs["Enabled"] != "true":
                    raise EndpointExists(arn)
                return arn
        arn = self._arn(application_arn)
        self.endpoints[arn] = {"Token": token, "Enabled": "true", "App": application_arn}
        return arn

    def get_endpoint_attributes(self, endpoint_arn: str) -> dict[str, str] | None:
        self.calls.append(("get", endpoint_arn))
        attrs = self.endpoints.get(endpoint_arn)
        return None if attrs is None else {k: v for k, v in attrs.items() if k != "App"}

    def set_endpoint_attributes(self, endpoint_arn: str, attributes: dict[str, str]) -> None:
        self.calls.append(("set", endpoint_arn))
        self.endpoints[endpoint_arn].update(attributes)

    def delete_endpoint(self, endpoint_arn: str) -> None:
        self.calls.append(("delete", endpoint_arn))
        self.endpoints.pop(endpoint_arn, None)

    def publish(self, endpoint_arn: str, message: str, attributes: dict[str, Any]) -> str:
        from app.notifications.gateway import PushError

        self.calls.append(("publish", endpoint_arn))
        if self.fail_publish:
            raise self.fail_publish.pop(0)
        attrs = self.endpoints.get(endpoint_arn)
        if attrs is None or attrs["Enabled"] != "true":
            raise PushError("sns_endpointdisabled", endpoint_gone=True)
        self.published.append((endpoint_arn, message, attributes))
        return f"msg-{len(self.published)}"


SNS_APPS = {
    "sns_android_platform_application_arn": "arn:aws:sns:ap-south-1:123456789012:app/GCM/onbusiness-gem-android",
    "sns_ios_sandbox_platform_application_arn": "arn:aws:sns:ap-south-1:123456789012:app/APNS_SANDBOX/onbusiness-gem-ios",
    "sns_ios_production_platform_application_arn": "arn:aws:sns:ap-south-1:123456789012:app/APNS/onbusiness-gem-ios",
}
