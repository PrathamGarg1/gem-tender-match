"""FastAPI application factory.

Run with exactly one Uvicorn worker: the durable background worker loop runs in
this process and owns the durable job leases.
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.errors import (
    ApiException,
    api_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from app.api.routes import admin, admin_ui, health, jobs, public, search, seller_ui, tenders
from app.config.settings import Settings, get_settings
from app.container import Container, build_container
from app.privacy.logging import configure_logging, correlation_id, new_correlation_id

log = logging.getLogger("app.http")

API_VERSION = "1.0.0"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}


def startup(container: Container) -> None:
    from app.catalog.index import load_served_index

    container.db.migrate()
    if container.catalog is not None:
        container.catalog.recover_after_restart()
    load_served_index(container)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    container: Container = app.state.container
    startup(container)
    worker = container.worker
    if worker is not None and app.state.run_worker:
        await worker.start()
        container.started["worker"] = True
    try:
        yield
    finally:
        if worker is not None and container.started.get("worker"):
            await worker.stop()
            container.started["worker"] = False
        if container.embedder is not None and hasattr(container.embedder, "close"):
            container.embedder.close()
        if container.gem is not None:
            await container.gem.aclose()
        if container.reader is not None:
            container.reader.close()
        container.db.close()


def create_app(settings: Settings | None = None, *, run_worker: bool = True, **overrides: Any) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    container = build_container(settings, **overrides)
    app = FastAPI(
        title="OnBusiness GeM Tender Match API",
        version=API_VERSION,
        lifespan=lifespan,
        docs_url="/docs" if settings.is_local else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.is_local else None,
    )
    app.state.container = container
    app.state.run_worker = run_worker
    app.add_exception_handler(ApiException, api_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        cid = new_correlation_id()
        token = correlation_id.set(cid)
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            for name, value in SECURITY_HEADERS.items():
                response.headers.setdefault(name, value)
            response.headers["X-Correlation-Id"] = cid
            return response
        finally:
            route = request.scope.get("route")
            # Route template only: never the raw path (bid numbers are fine but query strings are not).
            log.info(
                "request",
                extra={
                    "method": request.method,
                    "route": getattr(route, "path", "unmatched"),
                    "status": status,
                    "duration_ms": int((time.perf_counter() - started) * 1000),
                },
            )
            correlation_id.reset(token)

    app.include_router(health.router)
    app.include_router(tenders.router)
    app.include_router(search.router)
    app.include_router(jobs.router)
    app.include_router(admin.router)
    app.include_router(public.router)
    _include_optional_routers(app, container)
    _install_openapi(app)
    return app


def _include_optional_routers(app: FastAPI, container: Container) -> None:
    app.include_router(admin_ui.build_router(container.settings.admin_static_dir))
    seller_ui.install_seller(app, container.settings.seller_static_dir)


def _install_openapi(app: FastAPI) -> None:
    """Publish every public contract model, including ones only used by clients."""
    from fastapi.openapi.utils import get_openapi
    from pydantic import BaseModel
    from pydantic.json_schema import JsonSchemaMode, models_json_schema

    from app.api import models

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
        mode: JsonSchemaMode = "validation"
        public: list[tuple[type[BaseModel], JsonSchemaMode]] = [
            (obj, mode)
            for obj in vars(models).values()
            if isinstance(obj, type)
            and issubclass(obj, BaseModel)
            and obj not in (BaseModel, models.StrictModel)
        ]
        _, extra = models_json_schema(public, ref_template="#/components/schemas/{model}")
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        for name, definition in extra.get("$defs", {}).items():
            components.setdefault(name, definition)
        for enum in (models.TenderReadStatus, models.AnalysisJobStatus, models.CatalogRunMode):
            components.setdefault(enum.__name__, {"type": "string", "enum": [e.value for e in enum]})
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
