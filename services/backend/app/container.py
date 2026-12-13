"""Application service container.

Everything external (GeM HTTP, S3, SNS, Bedrock, Cognito JWKS, embeddings) is
behind an interface so tests can inject fakes without touching production code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from app.api.ratelimit import SlidingWindowLimiter
from app.config.secrets import AppSecrets, load_secrets
from app.config.settings import Settings
from app.db.database import Database
from app.privacy.crypto import Hasher
from app.search.embedder import Embedder
from app.search.service import SearchService
from app.search.vectors import VectorIndex
from app.storage.objects import LocalObjectStore, ObjectStore, S3ObjectStore

if TYPE_CHECKING:
    from app.ai.bedrock import ModelClient
    from app.api.auth import AdminTokenVerifier
    from app.catalog.service import CatalogService
    from app.documents.reader import TenderReader
    from app.gem.http import GemHttp
    from app.jobs.reads import TenderReadService
    from app.jobs.service import JobService
    from app.jobs.worker import Worker
    from app.notifications.service import NotificationService
    from app.ops.metrics import OpsMetrics


@dataclass
class Limiters:
    feed: SlidingWindowLimiter
    search: SlidingWindowLimiter
    analysis: SlidingWindowLimiter

    @classmethod
    def from_settings(cls, s: Settings) -> Limiters:
        return cls(
            feed=SlidingWindowLimiter(s.feed_rate_per_minute, 60),
            search=SlidingWindowLimiter(s.search_rate_per_minute, 60),
            analysis=SlidingWindowLimiter(s.analysis_jobs_per_hour, 3600),
        )


@dataclass
class Container:
    settings: Settings
    db: Database
    secrets: AppSecrets
    hasher: Hasher
    vectors: VectorIndex
    embedder: Embedder | None
    search: SearchService
    objects: ObjectStore
    limiters: Limiters
    gem: GemHttp | None = None
    catalog: CatalogService | None = None
    reader: TenderReader | None = None
    model: ModelClient | None = None
    reads: TenderReadService | None = None
    jobs: JobService | None = None
    notifications: NotificationService | None = None
    admin_auth: AdminTokenVerifier | None = None
    worker: Worker | None = None
    metrics: OpsMetrics | None = None
    started: dict[str, bool] = field(default_factory=dict)
    extras: dict[str, Any] = field(default_factory=dict)


def build_object_store(settings: Settings) -> ObjectStore:
    if settings.object_store == "local":
        return LocalObjectStore(settings.local_object_store_dir)
    if not settings.s3_bucket:
        raise RuntimeError("S3_BUCKET is required when OBJECT_STORE=s3")
    return S3ObjectStore(settings.s3_bucket, settings.aws_primary_region, settings.kms_key_arn)


def build_embedder(settings: Settings) -> Embedder | None:
    if settings.embedding_model_dir is None:
        return None
    from app.search.embedder import FastEmbedEmbedder

    return FastEmbedEmbedder(
        settings.embedding_model_dir,
        settings.embedding_model_name,
        settings.embedding_workers,
        settings.embedding_batch_size,
    )


def build_container(settings: Settings, **overrides: Any) -> Container:
    db = overrides.pop("db", None) or Database(settings.database_path, settings.db_pool_size)
    app_secrets = overrides.pop("secrets", None) or load_secrets(settings)
    vectors = VectorIndex()
    embedder = overrides.pop("embedder") if "embedder" in overrides else build_embedder(settings)
    objects = overrides.pop("objects", None) or build_object_store(settings)
    container = Container(
        settings=settings,
        db=db,
        secrets=app_secrets,
        hasher=Hasher(app_secrets),
        vectors=vectors,
        embedder=embedder,
        search=SearchService(db, vectors, embedder),
        objects=objects,
        limiters=Limiters.from_settings(settings),
    )
    _wire_services(container, overrides)
    for key, value in overrides.items():
        setattr(container, key, value)
    return container


def _wire_services(container: Container, overrides: dict[str, Any]) -> None:
    """Construct the real service graph; overrides replace individual components."""
    from app.api.auth import AdminTokenVerifier
    from app.catalog.service import CatalogService
    from app.gem.http import GemHttp

    s = container.settings
    container.gem = overrides.pop("gem", None) or GemHttp(s)
    container.catalog = CatalogService(container)
    from app.documents.reader import TenderReader

    container.reader = TenderReader(container)
    if "model" in overrides:
        container.model = overrides.pop("model")
    elif s.ai_provider == "bedrock":
        from app.ai.bedrock import BedrockModelClient

        container.model = BedrockModelClient(s)
    from app.jobs.reads import TenderReadService

    container.reads = TenderReadService(container)
    from app.jobs.leases import WorkQueue
    from app.jobs.service import JobService
    from app.jobs.worker import Worker

    queue = WorkQueue(container.db, s.lease_seconds)
    container.jobs = JobService(container, container.reads, queue)
    container.reads.on_state = container.jobs.on_read_state
    container.worker = Worker(container, container.jobs, queue)
    container.admin_auth = overrides.pop("admin_auth", None) or AdminTokenVerifier(s)
    from app.ops.metrics import OpsMetrics, udp_sink

    sink = overrides.pop("metrics_sink", None)
    if sink is None and s.metrics_emf_endpoint:
        sink = udp_sink(s.metrics_emf_endpoint)
    container.metrics = OpsMetrics(container, sink)
    from app.notifications.service import NotificationService

    if "push_gateway" in overrides:
        container.notifications = NotificationService(container, overrides.pop("push_gateway"))
    elif s.push_provider == "sns":
        from app.notifications.gateway import SnsPushGateway

        container.notifications = NotificationService(container, SnsPushGateway(s))
