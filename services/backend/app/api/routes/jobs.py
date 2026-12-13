from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import StreamingResponse

from app.api.deps import get_container
from app.api.errors import ApiException
from app.api.models import (
    AnalysisJob,
    BestThreeResponse,
    ErrorEnvelope,
    NotificationRegistration,
    NotificationRegistrationResult,
    SellerPreferences,
)
from app.container import Container
from app.jobs.service import JobService, job_event_payload
from app.notifications.service import NotificationService

router = APIRouter(prefix="/v1/analysis-jobs", tags=["analysis"])

ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorEnvelope},
    409: {"model": ErrorEnvelope},
    410: {"model": ErrorEnvelope},
    422: {"model": ErrorEnvelope},
    429: {"model": ErrorEnvelope},
    503: {"model": ErrorEnvelope},
}
SSE_POLL_S = 0.5
SSE_HEARTBEAT_S = 15.0
SSE_MAX_S = 900.0


def jobs_of(container: Container) -> JobService:
    if container.jobs is None:
        raise ApiException(503, "analysis_unavailable", "Analysis is not available.", retryable=True)
    return container.jobs


@router.get("/{job_id}", response_model=AnalysisJob, responses=ERRORS)
def get_job(
    job_id: str,
    x_job_token: str | None = Header(default=None, alias="X-Job-Token"),
    container: Container = Depends(get_container),
) -> AnalysisJob:
    return jobs_of(container).job_state(job_id, x_job_token)


@router.get(
    "/{job_id}/events",
    responses={
        **ERRORS,
        200: {"content": {"text/event-stream": {}}, "description": "Server-sent job events"},
    },
)
async def job_events(
    job_id: str,
    request: Request,
    x_job_token: str | None = Header(default=None, alias="X-Job-Token"),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    container: Container = Depends(get_container),
) -> StreamingResponse:
    jobs = jobs_of(container)
    jobs.authorize(job_id, x_job_token)
    try:
        last = int(last_event_id) if last_event_id is not None else -1
    except ValueError:
        last = -1

    async def stream() -> AsyncIterator[str]:
        nonlocal last
        loop = asyncio.get_running_loop()
        started = beat = loop.time()
        yield "retry: 2000\n\n"
        while loop.time() - started < SSE_MAX_S:
            if await request.is_disconnected():
                return
            seq = jobs.event_seq(job_id)
            if seq is None or seq[1] == "expired":
                yield 'event: expired\ndata: {"code":"job_expired"}\n\n'
                return
            if seq[0] == last and seq[1] == "complete":
                return
            if seq[0] != last:
                last = seq[0]
                snapshot = jobs.snapshot(job_id)
                yield f"id: {last}\nevent: job\ndata: {job_event_payload(snapshot)}\n\n"
                beat = loop.time()
                if snapshot.status.value == "complete":
                    return
            elif loop.time() - beat >= SSE_HEARTBEAT_S:
                yield ": heartbeat\n\n"
                beat = loop.time()
            await asyncio.sleep(SSE_POLL_S)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/{job_id}/rank", response_model=BestThreeResponse, responses=ERRORS)
async def rank(
    job_id: str,
    preferences: SellerPreferences,
    x_job_token: str | None = Header(default=None, alias="X-Job-Token"),
    container: Container = Depends(get_container),
) -> BestThreeResponse:
    return await jobs_of(container).rank(job_id, x_job_token, preferences)


def notifications_of(container: Container) -> NotificationService:
    if container.notifications is None:
        raise ApiException(503, "push_unavailable", "Notifications are not available right now.")
    return container.notifications


@router.put("/{job_id}/notification", response_model=NotificationRegistrationResult, responses=ERRORS)
def register_notification(
    job_id: str,
    registration: NotificationRegistration,
    x_job_token: str | None = Header(default=None, alias="X-Job-Token"),
    container: Container = Depends(get_container),
) -> NotificationRegistrationResult:
    return notifications_of(container).register(job_id, x_job_token, registration)


@router.delete("/{job_id}/notification", status_code=204, responses=ERRORS)
def delete_notification(
    job_id: str,
    x_job_token: str | None = Header(default=None, alias="X-Job-Token"),
    container: Container = Depends(get_container),
) -> Response:
    notifications_of(container).unregister(job_id, x_job_token)
    return Response(status_code=204)
