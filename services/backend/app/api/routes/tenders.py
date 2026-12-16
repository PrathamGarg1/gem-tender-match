from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import enforce, get_container, ip_key
from app.api.errors import ApiException
from app.api.models import ErrorEnvelope, TenderDetail, TenderFeedResponse
from app.container import Container
from app.db.database import iso, utcnow
from app.db.products import product_counts
from app.db.tenders import catalog_meta, feed_page

router = APIRouter(prefix="/v1/tenders", tags=["tenders"])

ERRORS: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorEnvelope},
    404: {"model": ErrorEnvelope},
    429: {"model": ErrorEnvelope},
}


@router.get("", response_model=TenderFeedResponse, responses=ERRORS)
def list_tenders(
    request: Request,
    cursor: str | None = Query(default=None, max_length=512),
    limit: int = Query(default=50, ge=1, le=50),
    sort: Literal["closing_soon", "newest"] = "closing_soon",
    container: Container = Depends(get_container),
) -> TenderFeedResponse:
    enforce(container.limiters.feed, ip_key(request, container))
    with container.db.read() as conn:
        try:
            items, next_cursor = feed_page(conn, sort, limit, cursor, iso(utcnow()))
        except (ValueError, TypeError) as exc:
            raise ApiException(400, "invalid_cursor", "The cursor is invalid.") from exc
        version, refreshed = catalog_meta(conn)
        counts = product_counts(container.db, conn, version) if not cursor and limit > 1 else None
    return TenderFeedResponse(
        product_counts=counts,
        items=items,
        next_cursor=next_cursor,
        catalog_version=version,
        last_refreshed_at=refreshed,
    )


@router.get("/{bid_number:path}", response_model=TenderDetail, responses=ERRORS)
def tender_detail(
    bid_number: str, request: Request, container: Container = Depends(get_container)
) -> TenderDetail:
    enforce(container.limiters.feed, ip_key(request, container))
    from app.jobs.detail import load_detail

    detail = load_detail(container, bid_number.strip())
    if detail is None:
        raise ApiException(404, "tender_not_found", "Tender not found.")
    return detail
