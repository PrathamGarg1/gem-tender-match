"""Typed environment configuration.

Every value is read from the environment (or an .env file in local development).
Secrets are referenced by Secrets Manager ARN in deployed environments and are
resolved at startup by ``app.config.secrets``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_GEM_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36"
)
DEFAULT_BEDROCK_MODEL_ID = "openai.gpt-oss-120b-1:0"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_env: Literal["local", "test", "development", "production"] = "local"
    app_name: str = "onbusiness-gem"
    log_level: str = "INFO"

    aws_primary_region: str = "ap-south-1"
    bedrock_region: str = "us-east-1"
    bedrock_model_id: str = DEFAULT_BEDROCK_MODEL_ID
    bedrock_extraction_max_tokens: int = 2048
    bedrock_rank_max_tokens: int = 3072
    bedrock_concurrency: int = Field(default=8, ge=1, le=16)
    bedrock_daily_input_token_limit: int = 20_000_000
    bedrock_daily_output_token_limit: int = 2_000_000
    bedrock_connect_timeout_s: float = 10.0
    bedrock_read_timeout_s: float = 120.0
    ai_provider: Literal["bedrock", "disabled"] = "bedrock"

    database_path: Path = Path("/var/lib/onbusiness-gem/app.db")
    temp_dir: Path = Path("/var/lib/onbusiness-gem/tmp")
    db_pool_size: int = Field(default=6, ge=2, le=32)

    object_store: Literal["s3", "local"] = "s3"
    local_object_store_dir: Path = Path("/var/lib/onbusiness-gem/objects")
    s3_bucket: str | None = None
    kms_key_arn: str | None = None

    sns_android_platform_application_arn: str | None = None
    sns_ios_sandbox_platform_application_arn: str | None = None
    sns_ios_production_platform_application_arn: str | None = None
    push_provider: Literal["sns", "disabled"] = "sns"

    cognito_region: str = "ap-south-1"
    cognito_user_pool_id: str | None = None
    cognito_app_client_id: str | None = None
    cognito_domain: str | None = Field(default=None, pattern=r"^[A-Za-z0-9.-]+$")
    cognito_jwks_url: str | None = None

    api_public_url: str = "http://localhost:8000"
    mobile_deep_link_scheme: str = "onbusinessgem"
    admin_static_dir: Path | None = None
    seller_static_dir: Path | None = None
    admin_public_overview: bool = False
    privacy_policy_url: str | None = None
    ios_team_id: str | None = None
    ios_bundle_identifier: str = "in.onbusiness.gemtendermatch"
    android_application_id: str = "in.onbusiness.gemtendermatch"
    android_cert_sha256: str = Field(
        default="", description="Comma-separated SHA-256 fingerprints. Prefix Direct builds with direct=."
    )

    gem_user_agent: str = DEFAULT_GEM_USER_AGENT
    gem_bidplus_base_url: str = "https://bidplus.gem.gov.in"
    gem_bidplus_rps: float = 2.0
    gem_host_rps: float = 2.0
    gem_bidplus_max_in_flight: int = 4
    gem_fulfilment_max_in_flight: int = 4
    gem_mkp_max_in_flight: int = 4
    gem_other_max_in_flight: int = 2
    # The catalog list walk has its own lane on bidplus (shared circuit breaker), so document
    # downloads keep gem_bidplus_rps. The walk starts at gem_list_initial_concurrency and adds
    # one request per round of clean pages up to gem_list_concurrency (AIMD). A 429 or an open
    # circuit halves it, pauses for Retry-After (or gem_list_backoff_pause_s) and holds growth
    # for gem_list_backoff_cooldown_s. A 403, HTML or bot page drops the walk to one request at
    # a time at gem_bidplus_rps for the rest of the run.
    gem_list_concurrency: int = Field(default=20, ge=1, le=50)
    gem_list_initial_concurrency: int = Field(default=4, ge=1, le=50)
    gem_list_backoff_pause_s: float = Field(default=5.0, ge=0, le=120)
    gem_list_backoff_cooldown_s: float = Field(default=30.0, ge=0, le=3600)
    # Cap on list request starts per second; unset means gem_list_concurrency.
    gem_list_rps: float | None = Field(default=None, gt=0)
    gem_max_file_bytes: int = 50_000_000
    gem_max_tender_bytes: int = 250_000_000
    gem_max_pdf_pages: int = 1000
    gem_max_redirects: int = 5
    gem_max_unzipped_bytes: int = 100_000_000
    gem_max_zip_ratio: int = 100
    gem_connect_timeout_s: float = 10.0
    gem_read_timeout_s: float = 60.0
    # httpx read timeout is per chunk. Also bound the entire download, including retries.
    gem_document_timeout_s: float = Field(default=180.0, gt=0, le=900)
    gem_circuit_cooldown_s: int = 1800
    gem_extra_approved_hosts: str = ""
    # GeM's final_end_date_sort values ending in Z are IST wall-clock times, confirmed
    # against bid-document "Bid End Date/Time" lines on 13 Dec 2026. A catalog refresh
    # is required before stored end_at values change.
    gem_end_date_z_is_ist: bool = True
    # Test-only switch: allows http:// fake GeM servers on loopback.
    gem_allow_insecure_test_hosts: bool = False

    ocr_languages: str = "eng+hin"
    ocr_workers: int = Field(default=4, ge=1, le=16)
    ocr_min_text_chars: int = 40
    ocr_dpi: int = 300

    embedding_model_name: str = "BAAI/bge-small-en-v1.5"
    embedding_model_dir: Path | None = None
    embedding_workers: int = Field(default=4, ge=1, le=16)
    # Measured on 4 x86 cores: 64 beat 256 by about 25 percent (less padding of short titles).
    embedding_batch_size: int = Field(default=64, ge=8, le=1024)

    job_token_hmac_secret_arn: str | None = None
    job_token_previous_hmac_secret_arn: str | None = None
    request_hmac_secret_arn: str | None = None
    # Direct secret values are accepted only for local and test environments.
    job_token_hmac_secret: str | None = None
    job_token_previous_hmac_secret: str | None = None
    request_hmac_secret: str | None = None

    hosted_zone_id: str | None = None
    hosted_zone_name: str | None = None
    api_domain_name: str | None = None
    acm_certificate_arn: str | None = None

    # Abuse and cost controls.
    feed_rate_per_minute: int = 120
    search_rate_per_minute: int = 60
    analysis_jobs_per_hour: int = 3
    analysis_active_jobs_per_ip: int = 1
    rank_calls_per_hour_per_job: int = 10
    analysis_queue_ceiling: int = 100
    active_tender_read_ceiling: int = 10
    trusted_proxy_hops: int = 1

    job_ttl_hours: int = 24
    # Keep the previous initial and maximum production read counts. A
    # development fixture can exercise the entire 50-result path in one batch.
    max_candidates_per_job: int = Field(
        default_factory=lambda data: 30 if data.get("app_env") == "production" else 50, ge=1, le=50
    )
    batch_size: int = Field(
        default_factory=lambda data: 10 if data.get("app_env") == "production" else 50, ge=1, le=50
    )
    strong_match_min_score: int = 70
    retry_delays_s: str = "60,600,3600"
    lease_seconds: int = 120
    worker_poll_interval_s: float = 1.0
    deep_read_max_age_hours: int = 24
    catalog_resume_max_age_hours: int = 24
    catalog_daily_refresh_hour_ist: int | None = Field(default=None, ge=-1, le=23)
    catalog_incremental_minutes: int = Field(
        default_factory=lambda data: 5 if data.get("app_env") == "production" else 0, ge=0, le=1440
    )

    @property
    def daily_refresh_hour_ist(self) -> int | None:
        hour = self.catalog_daily_refresh_hour_ist
        if hour is None:
            return 5 if self.app_env == "production" else None
        return hour if hour >= 0 else None

    metrics_namespace: str = "OnBusinessGem"
    # CloudWatch agent EMF listener, for example udp://127.0.0.1:25888. Unset disables metrics.
    metrics_emf_endpoint: str | None = None
    metrics_log_group: str | None = None
    litestream_config: Path | None = None
    # SSM path holding optional tuning parameters (see app/config/tuning.py). Unset on AWS means
    # the default path for APP_ENV; set to "off" to disable.
    tuning_parameter_path: str | None = None

    @field_validator("retry_delays_s")
    @classmethod
    def _validate_delays(cls, value: str) -> str:
        parts = [p.strip() for p in value.split(",") if p.strip()]
        if not parts or any(not p.isdigit() for p in parts):
            raise ValueError("retry_delays_s must be a comma separated list of seconds")
        return value

    @model_validator(mode="after")
    def _production_requirements(self) -> Settings:
        if self.app_env == "production":
            missing = [
                name
                for name in (
                    "s3_bucket",
                    "cognito_domain",
                    "cognito_user_pool_id",
                    "cognito_app_client_id",
                    "job_token_hmac_secret_arn",
                    "request_hmac_secret_arn",
                )
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError(f"production configuration missing: {', '.join(missing)}")
            if self.job_token_hmac_secret or self.request_hmac_secret:
                raise ValueError("direct HMAC secret values are not allowed in production")
            if self.gem_allow_insecure_test_hosts:
                raise ValueError("gem_allow_insecure_test_hosts is not allowed in production")
            if self.cognito_jwks_url and not self.cognito_jwks_url.startswith("https://"):
                raise ValueError("cognito_jwks_url must be HTTPS in production")
            if self.embedding_model_dir is None:
                raise ValueError("production requires EMBEDDING_MODEL_DIR with the pinned model artifact")
        return self

    @property
    def retry_delays(self) -> list[int]:
        return [int(p) for p in self.retry_delays_s.split(",") if p.strip()]

    @property
    def is_local(self) -> bool:
        return self.app_env in ("local", "test")

    @property
    def cognito_issuer(self) -> str | None:
        if not self.cognito_user_pool_id:
            return None
        return f"https://cognito-idp.{self.cognito_region}.amazonaws.com/{self.cognito_user_pool_id}"

    @property
    def bedrock_model_arn(self) -> str:
        return f"arn:aws:bedrock:{self.bedrock_region}::foundation-model/{self.bedrock_model_id}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    from app.config.tuning import apply_tuning

    return apply_tuning(Settings())
