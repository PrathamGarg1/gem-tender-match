"""Optional performance tuning from SSM Parameter Store, read once at startup.

On AWS the owner can change these without a code change or a stack update:

    aws ssm put-parameter --name /onbusiness/gem-tender-match/prod/tuning/gem-list-concurrency \\
        --type String --value 10 --overwrite
    scripts/deploy/update_instance.sh   # restarts the service, which reads the new value

A value set in the process environment wins over SSM. Missing parameters keep the default;
an invalid value is ignored with a warning, so a typo never stops the service.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from app.config.settings import Settings

log = logging.getLogger(__name__)

# Settings field -> parameter name under the tuning path. Keep in step with
# infra/cdk/lib/config.ts (tuningParameters), which grants the instance read access.
TUNING_PARAMETERS = {
    "gem_list_concurrency": "gem-list-concurrency",
    "gem_list_rps": "gem-list-rps",
    "gem_list_initial_concurrency": "gem-list-initial-concurrency",
    "gem_list_backoff_pause_s": "gem-list-backoff-pause-s",
    "gem_list_backoff_cooldown_s": "gem-list-backoff-cooldown-s",
    "bedrock_concurrency": "bedrock-concurrency",
    "embedding_workers": "embedding-workers",
    "embedding_batch_size": "embedding-batch-size",
    "ocr_workers": "ocr-workers",
    "max_candidates_per_job": "max-candidates-per-job",
}
ENV_PATHS = {"production": "prod", "development": "dev"}

Fetch = Callable[[list[str]], dict[str, str]]


def tuning_path(settings: Settings) -> str | None:
    if settings.tuning_parameter_path:
        path = settings.tuning_parameter_path.rstrip("/")
        return None if path == "off" else path
    # Only the AWS instance (S3 object store) reads SSM by default.
    env = ENV_PATHS.get(settings.app_env)
    if env is None or settings.object_store != "s3":
        return None
    return f"/onbusiness/gem-tender-match/{env}/tuning"


def ssm_fetch(region: str) -> Fetch:
    def fetch(names: list[str]) -> dict[str, str]:
        import boto3
        from botocore.config import Config

        client = boto3.client(
            "ssm",
            region_name=region,
            config=Config(connect_timeout=3, read_timeout=5, retries={"max_attempts": 2}),
        )
        response = client.get_parameters(Names=names)
        return {p["Name"]: p["Value"] for p in response.get("Parameters", [])}

    return fetch


def apply_tuning(settings: Settings, fetch: Fetch | None = None) -> Settings:
    path = tuning_path(settings)
    if path is None:
        return settings
    wanted = {
        f"{path}/{name}": field
        for field, name in TUNING_PARAMETERS.items()
        if field.upper() not in os.environ and field not in os.environ
    }
    if not wanted:
        return settings
    try:
        found = (fetch or ssm_fetch(settings.aws_primary_region))(sorted(wanted))
    except Exception as exc:
        log.warning("tuning parameters unavailable; using defaults", extra={"error_type": type(exc).__name__})
        return settings
    overrides: dict[str, Any] = {}
    for name, value in sorted(found.items()):
        field = wanted.get(name)
        if field is None:
            continue
        try:
            Settings.model_validate({**settings.model_dump(), **overrides, field: value.strip()})
        except ValidationError:
            log.warning("ignoring invalid tuning parameter", extra={"parameter": name})
            continue
        overrides[field] = value.strip()
    if not overrides:
        return settings
    tuned = Settings.model_validate({**settings.model_dump(), **overrides})
    log.info("tuning parameters applied", extra={"tuning": {k: getattr(tuned, k) for k in overrides}})
    return tuned
