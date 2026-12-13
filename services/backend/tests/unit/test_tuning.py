"""SSM tuning parameters: optional, validated, and overridden by the environment."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.config.settings import Settings
from app.config.tuning import TUNING_PARAMETERS, apply_tuning, tuning_path

PROD_PATH = "/onbusiness/gem-tender-match/prod/tuning"


def aws_settings(**extra: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "production",
        "object_store": "s3",
        "s3_bucket": "bucket",
        "cognito_user_pool_id": "pool",
        "cognito_app_client_id": "client",
        "job_token_hmac_secret_arn": "arn:job",
        "request_hmac_secret_arn": "arn:request",
        "embedding_model_dir": Path("/models"),
        **extra,
    }
    return Settings(**values)


class FakeSsm:
    def __init__(self, values: dict[str, str]) -> None:
        self.values = values
        self.calls: list[list[str]] = []

    def __call__(self, names: list[str]) -> dict[str, str]:
        self.calls.append(names)
        return {n: v for n, v in self.values.items() if n in names}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for field in TUNING_PARAMETERS:
        monkeypatch.delenv(field.upper(), raising=False)


def test_defaults_without_parameters() -> None:
    settings = Settings(app_env="test")
    assert settings.gem_list_concurrency == 20
    assert settings.gem_list_rps == 20.0
    assert settings.bedrock_concurrency == 8
    assert settings.embedding_workers == 4
    assert settings.ocr_workers == 4
    ssm = FakeSsm({})
    assert apply_tuning(aws_settings(), ssm).gem_list_concurrency == 20
    assert ssm.calls == [sorted(f"{PROD_PATH}/{n}" for n in TUNING_PARAMETERS.values())]


def test_parameters_override_defaults() -> None:
    ssm = FakeSsm({f"{PROD_PATH}/gem-list-concurrency": "50", f"{PROD_PATH}/bedrock-concurrency": " 6\n"})
    tuned = apply_tuning(aws_settings(), ssm)
    assert tuned.gem_list_concurrency == 50
    assert tuned.bedrock_concurrency == 6
    assert tuned.ocr_workers == 4


def test_invalid_values_are_ignored() -> None:
    ssm = FakeSsm({f"{PROD_PATH}/gem-list-concurrency": "51", f"{PROD_PATH}/ocr-workers": "two"})
    tuned = apply_tuning(aws_settings(), ssm)
    assert tuned.gem_list_concurrency == 20
    assert tuned.ocr_workers == 4


def test_environment_wins_over_ssm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEM_LIST_CONCURRENCY", "10")
    ssm = FakeSsm({f"{PROD_PATH}/gem-list-concurrency": "30"})
    tuned = apply_tuning(aws_settings(), ssm)
    assert tuned.gem_list_concurrency == 10
    assert f"{PROD_PATH}/gem-list-concurrency" not in ssm.calls[0]


def test_ssm_failure_keeps_defaults() -> None:
    def broken(names: list[str]) -> dict[str, str]:
        raise RuntimeError("no network")

    assert apply_tuning(aws_settings(), broken).gem_list_concurrency == 20


def test_paths() -> None:
    assert tuning_path(aws_settings()) == PROD_PATH
    assert tuning_path(aws_settings(app_env="development")) == "/onbusiness/gem-tender-match/dev/tuning"
    assert tuning_path(Settings(app_env="local")) is None
    assert tuning_path(Settings(app_env="development", object_store="local")) is None
    assert tuning_path(aws_settings(tuning_parameter_path="off")) is None
    assert tuning_path(Settings(app_env="local", tuning_parameter_path="/x/")) == "/x"


def test_bounds() -> None:
    with pytest.raises(ValueError):
        Settings(app_env="test", gem_list_concurrency=51)
    with pytest.raises(ValueError):
        Settings(app_env="test", gem_list_concurrency=0)
    assert Settings(app_env="test", gem_list_concurrency=50).gem_list_concurrency == 50
