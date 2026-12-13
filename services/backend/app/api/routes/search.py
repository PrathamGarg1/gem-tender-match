from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, Request

from app.api.deps import enforce, get_container, ip_key
from app.api.errors import ApiException
from app.api.models import ErrorEnvelope, SearchRequest, SearchResponse
from app.container import Container
from app.db.tenders import candidate_from_row

router = APIRouter(prefix="/v1", tags=["search"])

ERRORS: dict[int | str, dict[str, Any]] = {
    409: {"model": ErrorEnvelope},
    422: {"model": ErrorEnvelope},
    429: {"model": ErrorEnvelope},
    503: {"model": ErrorEnvelope},
}


@router.post("/search", response_model=SearchResponse, responses=ERRORS)
def search(
    body: SearchRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    container: Container = Depends(get_container),
) -> SearchResponse:
    key = ip_key(request, container)
    enforce(container.limiters.search, key)
    if idempotency_key is not None:
        try:
            uuid.UUID(idempotency_key)
        except ValueError as exc:
            raise ApiException(422, "invalid_idempotency_key", "Idempotency-Key must be a UUID.") from exc

    if body.start_analysis:
        if container.jobs is None:
            raise ApiException(503, "analysis_unavailable", "Analysis is not available.", retryable=True)
        if idempotency_key is None:
            raise ApiException(422, "idempotency_key_required", "Idempotency-Key is required.")
        response: SearchResponse = container.jobs.search_and_start(body, idempotency_key, key)
        return response

    result = container.search.search(body.query, body.limit)
    return SearchResponse(
        catalog_version=result.catalog_version,
        took_ms=result.took_ms,
        candidates=[candidate_from_row(h.row, h.hybrid_score, h.read_state) for h in result.hits],
        analysis_job=None,
    )
