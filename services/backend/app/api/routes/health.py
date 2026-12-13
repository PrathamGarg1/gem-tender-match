from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.deps import get_container
from app.api.models import HealthLive, HealthReady
from app.container import Container

router = APIRouter(prefix="/v1/health", tags=["health"])


@router.get("/live", response_model=HealthLive)
def live() -> HealthLive:
    return HealthLive(status="ok")


@router.get("/ready", response_model=HealthReady, responses={503: {"model": HealthReady}})
def ready(container: Container = Depends(get_container)) -> JSONResponse:
    checks = {
        "migrations": not container.db.pending_migrations(),
        "catalog_index": container.vectors.snapshot is not None,
        "worker": container.started.get("worker", False),
    }
    ok = all(checks.values())
    body = HealthReady(status="ready" if ok else "not_ready", checks=checks)
    return JSONResponse(status_code=200 if ok else 503, content=body.model_dump())
