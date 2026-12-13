from __future__ import annotations

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.models import APIError, ErrorEnvelope


class ApiException(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.error = APIError(
            code=code,
            message=message,
            retryable=retryable,
            retry_after_seconds=retry_after_seconds,
        )


def error_response(exc: ApiException) -> JSONResponse:
    headers = {}
    if exc.error.retry_after_seconds is not None:
        headers["Retry-After"] = str(exc.error.retry_after_seconds)
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorEnvelope(error=exc.error).model_dump(),
        headers=headers,
    )


async def api_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiException)
    return error_response(exc)


async def validation_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Report only field locations, never submitted values.
    fields = sorted({".".join(str(p) for p in e.get("loc", ())[1:]) for e in exc.errors()})
    return error_response(
        ApiException(422, "invalid_request", f"Invalid fields: {', '.join(fields) or 'body'}")
    )


async def http_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
    return error_response(ApiException(exc.status_code, code, str(exc.detail)))


def not_found(message: str = "Not found") -> ApiException:
    return ApiException(404, "not_found", message)


def rate_limited(code: str, retry_after: int, message: str, *, status: int = 429) -> ApiException:
    return ApiException(status, code, message, retryable=True, retry_after_seconds=retry_after)
