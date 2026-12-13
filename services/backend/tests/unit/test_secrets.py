from __future__ import annotations

from typing import Any

import pytest

from app.config import secrets
from app.config.settings import Settings

JOB = "arn:aws:secretsmanager:ap-south-1:439446323592:secret:job"
REQUEST = "arn:aws:secretsmanager:ap-south-1:439446323592:secret:request"


class NotFound(Exception):
    pass


class FakeSecretsManager:
    class exceptions:
        ResourceNotFoundException = NotFound

    def __init__(self, versions: dict[tuple[str, str], str]) -> None:
        self.versions = versions

    def get_secret_value(self, SecretId: str, VersionStage: str) -> dict[str, Any]:
        try:
            return {"SecretString": self.versions[(SecretId, VersionStage)]}
        except KeyError:
            raise NotFound from None


def settings() -> Settings:
    return Settings(app_env="test", job_token_hmac_secret_arn=JOB, request_hmac_secret_arn=REQUEST)


def use(monkeypatch: pytest.MonkeyPatch, versions: dict[tuple[str, str], str]) -> None:
    monkeypatch.setattr(secrets, "_client", lambda region: FakeSecretsManager(versions))


def test_previous_job_token_key_comes_from_awsprevious_after_rotation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use(
        monkeypatch,
        {
            (JOB, "AWSCURRENT"): "n" * 40,
            (JOB, "AWSPREVIOUS"): '{"value": "' + "o" * 40 + '"}',
            (REQUEST, "AWSCURRENT"): "r" * 40,
        },
    )
    loaded = secrets.load_secrets(settings())
    assert loaded.job_token_current.secret == b"n" * 40
    assert loaded.job_token_previous is not None
    assert loaded.job_token_previous.secret == b"o" * 40
    assert loaded.job_token_previous.version != loaded.job_token_current.version


def test_no_previous_version_before_the_first_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, {(JOB, "AWSCURRENT"): "n" * 40, (REQUEST, "AWSCURRENT"): "r" * 40})
    assert secrets.load_secrets(settings()).job_token_previous is None


def test_missing_current_version_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, {(REQUEST, "AWSCURRENT"): "r" * 40})
    with pytest.raises(NotFound):
        secrets.load_secrets(settings())


def test_short_secret_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, {(JOB, "AWSCURRENT"): "short", (REQUEST, "AWSCURRENT"): "r" * 40})
    with pytest.raises(secrets.SecretConfigurationError):
        secrets.load_secrets(settings())
