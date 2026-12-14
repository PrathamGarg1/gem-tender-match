"""HTTP access to GeM hosts.

Every request goes through the per-host limiter and circuit breaker, validates
every URL and redirect target against the SSRF policy, streams with a hard byte
limit and rejects HTML/bot pages even when the status is 200.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

import httpx

from app.config.settings import Settings
from app.documents.urls import UnsafeUrlError, UrlPolicy, system_resolver
from app.gem.limiter import CircuitOpenError, HostLimiter, LimiterRegistry, Priority

log = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
# Respect GeM backoff and the shared host circuit. A new inline attempt
# cannot make progress while requests to the host are suspended.
NO_INLINE_RETRY = frozenset({"http_429", "circuit_open"})
BOT_MARKERS = (
    "captcha",
    "access denied",
    "are you a robot",
    "unusual traffic",
    "request unsuccessful",
    "the requested url was rejected",
    "please enable javascript",
    "checking your browser",
    "cf-browser-verification",
    "challenge-platform",
    "incapsula",
    "bot detection",
    "security check",
)
LOGIN_MARKERS = ("login", "sign in", "signin", "session expired")


def parse_retry_after(value: str | None, *, now: float | None = None) -> float | None:
    """Retry-After as seconds from now: delta-seconds or an HTTP date. None if absent or invalid."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        return None
    current = time.time() if now is None else now
    return max(0.0, when.timestamp() - current)


class FetchError(Exception):
    def __init__(
        self,
        code: str,
        *,
        retryable: bool,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.status = status
        # Seconds the server (Retry-After) or our own circuit breaker asked us to wait.
        self.retry_after = retry_after


class BotPageError(FetchError):
    def __init__(self, family: str) -> None:
        super().__init__("bot_page", retryable=True)
        self.family = family


@dataclass
class FetchResult:
    url: str
    status: int
    content_type: str
    body: bytes
    etag: str | None = None
    last_modified: str | None = None
    location: str | None = None
    content_disposition: str | None = None
    redirects: list[str] = field(default_factory=list)
    retry_after: float | None = None


@dataclass(frozen=True)
class ListSession:
    """CSRF token for the GeM list endpoint; its cookies live in the GemHttp client's jar."""

    token: str
    fetched_at: float


def looks_like_json(body: bytes) -> bool:
    """True only for a body that parses as a JSON object or array. Never uses the content type:
    GeM's list endpoint sends JSON labelled text/html."""
    text = body.lstrip(b" \t\r\n")
    if text.startswith(b"\xef\xbb\xbf"):
        text = text[3:].lstrip(b" \t\r\n")
    if text[:1] not in (b"{", b"["):
        return False
    try:
        json.loads(text)
    except (UnicodeDecodeError, ValueError):
        return False
    return True


def looks_like_html(content_type: str, body: bytes) -> bool:
    if looks_like_json(body):
        return False
    head = body[:2048].lstrip().lower()
    return (
        "html" in content_type.lower()
        or head.startswith(b"<!doctype html")
        or head.startswith(b"<html")
        or b"<html" in head[:512]
    )


def is_bot_page(content_type: str, body: bytes) -> bool:
    if body.lstrip()[:5] == b"%PDF-" or body[:2] == b"PK" or looks_like_json(body):
        return False
    if not looks_like_html(content_type, body) and b"captcha" not in body[:4096].lower():
        return False
    text = body[:16384].decode("utf-8", errors="ignore").lower()
    return any(marker in text for marker in BOT_MARKERS)


def is_login_page(content_type: str, body: bytes) -> bool:
    if not looks_like_html(content_type, body):
        return False
    text = body[:16384].decode("utf-8", errors="ignore").lower()
    return "<form" in text and any(m in text for m in LOGIN_MARKERS) and "password" in text


class GemHttp:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        policy: UrlPolicy | None = None,
        limiters: LimiterRegistry | None = None,
        inline_retry_delays: tuple[float, ...] = (1.0, 4.0),
    ) -> None:
        self.settings = settings
        extra = frozenset(
            h.strip().lower() for h in settings.gem_extra_approved_hosts.split(",") if h.strip()
        )
        self.policy = policy or UrlPolicy(
            extra_hosts=extra,
            allow_insecure_test_hosts=settings.gem_allow_insecure_test_hosts,
            resolver=None if settings.gem_allow_insecure_test_hosts else system_resolver,
        )
        self.limiters = limiters or LimiterRegistry(
            bidplus_rps=settings.gem_bidplus_rps,
            host_rps=settings.gem_host_rps,
            in_flight={
                "bidplus.gem.gov.in": settings.gem_bidplus_max_in_flight,
                "fulfilment.gem.gov.in": settings.gem_fulfilment_max_in_flight,
                "mkp.gem.gov.in": settings.gem_mkp_max_in_flight,
                "other": settings.gem_other_max_in_flight,
            },
            cooldown_s=settings.gem_circuit_cooldown_s,
            list_rps=settings.gem_list_rps or float(settings.gem_list_concurrency),
            list_in_flight=settings.gem_list_concurrency,
            list_host=urlsplit(settings.gem_bidplus_base_url).hostname or "bidplus.gem.gov.in",
        )
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self.inline_retry_delays = inline_retry_delays
        self.list_session: ListSession | None = None
        self.list_session_lock = asyncio.Lock()

    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                transport=self._transport,
                follow_redirects=False,
                timeout=httpx.Timeout(
                    self.settings.gem_read_timeout_s, connect=self.settings.gem_connect_timeout_s
                ),
                headers={"User-Agent": self.settings.gem_user_agent},
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        self.list_session = None

    async def fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
        priority: Priority = Priority.INTERACTIVE,
        max_bytes: int | None = None,
        allow_html: bool = False,
        expect_json: bool = False,
        page_checks: bool = True,
        lane: str | None = None,
    ) -> FetchResult:
        """Fetch with short inline retries for transient errors. Long retries are job-level.

        expect_json accepts a JSON body whatever its content type; other bodies still get the
        bot, login and HTML checks. page_checks=False skips those checks entirely (allow_html
        must be set) for pages whose content the caller validates itself. lane selects a
        separate limiter on the same host (LIST_LANE for the catalog list endpoint).
        """
        if not page_checks and not allow_html:
            raise ValueError("page_checks=False requires allow_html=True")
        attempt = 0
        while True:
            try:
                return await self._fetch_once(
                    url,
                    method=method,
                    headers=headers or {},
                    data=data,
                    priority=priority,
                    max_bytes=max_bytes or self.settings.gem_max_file_bytes,
                    allow_html=allow_html,
                    expect_json=expect_json,
                    page_checks=page_checks,
                    lane=lane,
                )
            except FetchError as exc:
                if (
                    not exc.retryable
                    or isinstance(exc, BotPageError)
                    or exc.code in NO_INLINE_RETRY
                    or attempt >= len(self.inline_retry_delays)
                ):
                    raise
                delay = self.inline_retry_delays[attempt] * (0.5 + random.random())  # noqa: S311 - jitter only
                attempt += 1
                await asyncio.sleep(delay)

    async def _fetch_once(
        self,
        url: str,
        *,
        method: str,
        headers: dict[str, str],
        data: dict[str, str] | None,
        priority: Priority,
        max_bytes: int,
        allow_html: bool,
        expect_json: bool = False,
        page_checks: bool = True,
        lane: str | None = None,
    ) -> FetchResult:
        try:
            current = self.policy.validate(url)
        except UnsafeUrlError as exc:
            raise FetchError(exc.code, retryable=False) from exc
        redirects: list[str] = []
        for _ in range(self.settings.gem_max_redirects + 1):
            host = urlsplit(current).hostname or ""
            limiter = self.limiters.for_host(host, lane)
            try:
                async with limiter.slot(priority):
                    result = await self._single(current, method, headers, data, max_bytes)
            except CircuitOpenError as exc:
                raise FetchError("circuit_open", retryable=True, retry_after=exc.retry_after) from exc
            except httpx.TimeoutException as exc:
                limiter.breaker.record_failure()
                raise FetchError("timeout", retryable=True) from exc
            except httpx.TransportError as exc:
                limiter.breaker.record_failure()
                raise FetchError("network_error", retryable=True) from exc

            if result.status in (301, 302, 303, 307, 308):
                location = result.location
                if not location:
                    raise FetchError("redirect_without_location", retryable=False)
                try:
                    current = self.policy.validate(urljoin(current, location))
                except UnsafeUrlError as exc:
                    raise FetchError("redirect_" + exc.code, retryable=False) from exc
                redirects.append(current)
                if result.status == 303:
                    method, data = "GET", None
                continue

            if result.status == 304 and ("If-None-Match" in headers or "If-Modified-Since" in headers):
                limiter.breaker.record_success()
                result.url = current
                return result
            if result.status in RETRYABLE_STATUS:
                limiter.breaker.record_failure()
                raise FetchError(
                    f"http_{result.status}",
                    retryable=True,
                    status=result.status,
                    retry_after=result.retry_after,
                )
            if result.status >= 400:
                limiter.breaker.record_success()
                raise FetchError(f"http_{result.status}", retryable=False, status=result.status)
            if page_checks and not (expect_json and looks_like_json(result.body)):
                self._check_page(limiter, result, allow_html=allow_html)
            if not result.body:
                raise FetchError("empty_response", retryable=False)
            limiter.breaker.record_success()
            result.redirects = redirects
            result.url = current
            return result
        raise FetchError("too_many_redirects", retryable=False)

    @staticmethod
    def _check_page(limiter: HostLimiter, result: FetchResult, *, allow_html: bool) -> None:
        if is_bot_page(result.content_type, result.body):
            limiter.breaker.trip_bot_page()
            log.warning("bot page detected; circuit opened", extra={"host_family": limiter.family})
            raise BotPageError(limiter.family)
        if is_login_page(result.content_type, result.body):
            raise FetchError("login_page", retryable=False)
        if not allow_html and looks_like_html(result.content_type, result.body):
            raise FetchError("html_response", retryable=False)

    async def _single(
        self,
        url: str,
        method: str,
        headers: dict[str, str],
        data: dict[str, str] | None,
        max_bytes: int,
    ) -> FetchResult:
        request = self.client().build_request(method, url, headers=headers, data=data)
        response = await self.client().send(request, stream=True)
        try:
            if response.is_redirect:
                return FetchResult(
                    url, response.status_code, "", b"", location=response.headers.get("location")
                )
            declared = response.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError("file_too_large", retryable=False)
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise FetchError("file_too_large", retryable=False)
                chunks.append(chunk)
            return FetchResult(
                url=url,
                status=response.status_code,
                content_type=response.headers.get("content-type", ""),
                body=b"".join(chunks),
                etag=response.headers.get("etag"),
                last_modified=response.headers.get("last-modified"),
                content_disposition=response.headers.get("content-disposition"),
                retry_after=parse_retry_after(response.headers.get("retry-after")),
            )
        finally:
            await response.aclose()
