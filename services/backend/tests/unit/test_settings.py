from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.config.settings import Settings

PRODUCTION: dict[str, Any] = {
    "app_env": "production",
    "cognito_domain": "login.example.test",
    "s3_bucket": "onbusiness-data",
    "cognito_user_pool_id": "ap-south-1_Pool",
    "cognito_app_client_id": "client",
    "job_token_hmac_secret_arn": "arn:aws:secretsmanager:ap-south-1:439446323592:secret:job",
    "request_hmac_secret_arn": "arn:aws:secretsmanager:ap-south-1:439446323592:secret:request",
    "embedding_model_dir": Path("/opt/models/bge-small-en-v1.5"),
}


def make(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **{**PRODUCTION, **overrides})  # type: ignore[call-arg]


def test_complete_production_configuration_is_accepted() -> None:
    assert make().app_env == "production"


def test_gem_end_dates_are_ist_wall_clocks() -> None:
    assert Settings(_env_file=None, app_env="test").gem_end_date_z_is_ist is True


@pytest.mark.parametrize(
    "missing",
    [
        "s3_bucket",
        "job_token_hmac_secret_arn",
        "cognito_domain",
        "cognito_app_client_id",
        "cognito_user_pool_id",
    ],
)
def test_production_requires_deployed_resources(missing: str) -> None:
    with pytest.raises(ValidationError, match=missing):
        make(**{missing: None})


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"job_token_hmac_secret": "x" * 40}, "direct HMAC secret values"),
        ({"gem_allow_insecure_test_hosts": True}, "gem_allow_insecure_test_hosts"),
        ({"cognito_jwks_url": "http://example.test"}, "must be HTTPS"),
        ({"cognito_domain": "broken;domain"}, "cognito_domain"),
        ({"embedding_model_dir": None}, "EMBEDDING_MODEL_DIR"),
    ],
)
def test_production_refuses_local_shortcuts(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        make(**overrides)
