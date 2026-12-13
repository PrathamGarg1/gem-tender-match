from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse

from app.api.auth import AdminPrincipal, require_admin
from app.api.deps import get_container
from app.api.errors import ApiException
from app.api.models import AdminMe, CatalogRun, CatalogRunList, CatalogRunMode, ErrorEnvelope, RebuildRequest
from app.catalog.service import CatalogConflictError, CatalogService
from app.container import Container

router = APIRouter(prefix="/v1/admin", tags=["admin"])

ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorEnvelope},
    403: {"model": ErrorEnvelope},
    404: {"model": ErrorEnvelope},
    409: {"model": ErrorEnvelope},
    422: {"model": ErrorEnvelope},
}


def _catalog(container: Container) -> CatalogService:
    if container.catalog is None:
        raise ApiException(503, "catalog_unavailable", "Catalog service unavailable.")
    return container.catalog


def _conflict(exc: CatalogConflictError) -> ApiException:
    status = 404 if exc.code == "not_found" else 409
    return ApiException(status, exc.code, exc.message)


def _key(value: str | None) -> str:
    if value is None:
        raise ApiException(422, "idempotency_key_required", "Idempotency-Key is required.")
    try:
        return str(uuid.UUID(value))
    except ValueError as exc:
        raise ApiException(422, "invalid_idempotency_key", "Idempotency-Key must be a UUID.") from exc


@router.get("/me", response_model=AdminMe, responses=ERRORS)
def me(principal: AdminPrincipal = Depends(require_admin)) -> AdminMe:
    return AdminMe(username=principal.username, groups=principal.groups)


@router.get("/catalog-runs", response_model=CatalogRunList, responses=ERRORS)
def list_runs(
    _: AdminPrincipal = Depends(require_admin), container: Container = Depends(get_container)
) -> CatalogRunList:
    catalog = _catalog(container)
    return CatalogRunList(status=catalog.status(), runs=catalog.list_runs())


async def _start(container: Container, mode: CatalogRunMode, key: str) -> JSONResponse:
    catalog = _catalog(container)
    try:
        run, created = catalog.start(mode, key)
    except CatalogConflictError as exc:
        raise _conflict(exc) from exc
    if created:
        catalog.launch(run.run_id)
    return JSONResponse(status_code=202 if created else 200, content=run.model_dump(mode="json"))


@router.post("/catalog/refresh", response_model=CatalogRun, status_code=202, responses=ERRORS)
async def refresh(
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _: AdminPrincipal = Depends(require_admin),
    container: Container = Depends(get_container),
) -> JSONResponse:
    return await _start(container, CatalogRunMode.refresh, _key(idempotency_key))


@router.post("/catalog/rebuild", response_model=CatalogRun, status_code=202, responses=ERRORS)
async def rebuild(
    body: RebuildRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _: AdminPrincipal = Depends(require_admin),
    container: Container = Depends(get_container),
) -> JSONResponse:
    assert body.confirmation == "REBUILD"
    return await _start(container, CatalogRunMode.rebuild, _key(idempotency_key))


@router.get("/catalog-runs/{run_id}", response_model=CatalogRun, responses=ERRORS)
def get_run(
    run_id: str, _: AdminPrincipal = Depends(require_admin), container: Container = Depends(get_container)
) -> CatalogRun:
    run = _catalog(container).get(run_id)
    if run is None:
        raise ApiException(404, "not_found", "Catalog run not found.")
    return run


@router.post("/catalog-runs/{run_id}/cancel", response_model=CatalogRun, responses=ERRORS)
def cancel_run(
    run_id: str, _: AdminPrincipal = Depends(require_admin), container: Container = Depends(get_container)
) -> CatalogRun:
    try:
        return _catalog(container).cancel(run_id)
    except CatalogConflictError as exc:
        raise _conflict(exc) from exc


@router.post("/catalog-runs/{run_id}/resume", response_model=CatalogRun, status_code=202, responses=ERRORS)
async def resume_run(
    run_id: str, _: AdminPrincipal = Depends(require_admin), container: Container = Depends(get_container)
) -> JSONResponse:
    catalog = _catalog(container)
    try:
        run = catalog.resume(run_id)
    except CatalogConflictError as exc:
        raise _conflict(exc) from exc
    catalog.launch(run.run_id)
    return JSONResponse(status_code=202, content=run.model_dump(mode="json"))
