"""Typed GeM list client built on the exact all-bids-data contract.

A list session mirrors the browser: GET /all-bids sets the session cookies (kept in the
shared GemHttp cookie jar) and exposes the CSRF token that the POST to /all-bids-data
must echo. The token is reused for LIST_SESSION_MAX_AGE_S (the cookie lives 1200 s) and
refreshed once when GeM rejects a request. Concurrent fetchers share the session: when a
token is rejected, only the first fetcher to notice opens a new session and the rest reuse it.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from app.gem.http import FetchError, GemHttp, ListSession
from app.gem.limiter import LIST_LANE, Priority
from app.gem.listing import (
    ListPage,
    ListSort,
    SchemaDriftError,
    extract_list_csrf,
    list_form,
    list_headers,
    list_payload,
    normalize_bid_number,
    parse_list_response,
    session_headers,
)

log = logging.getLogger(__name__)

LIST_MAX_BYTES = 5_000_000
SESSION_PAGE_MAX_BYTES = 2_000_000
LIST_SESSION_MAX_AGE_S = 900.0
CSRF_COOKIE = "csrf_gem_cookie"
# GeM accepted this placeholder on 13 Dec 2026. Used only when the session page yields no token.
FALLBACK_CSRF = "dummy"
SESSION_RETRY_CODES = frozenset({"http_403", "html_response", "login_page"})


class GemListClient:
    def __init__(self, http: GemHttp, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.http = http
        self.base_url = http.settings.gem_bidplus_base_url.rstrip("/")
        self.host = urlsplit(self.base_url).hostname or ""
        self.clock = clock

    async def _session_token(self, priority: Priority, *, rejected: str | None = None) -> str:
        async with self.http.list_session_lock:
            current = self.http.list_session
            if (
                current is not None
                and current.token != rejected
                and self.clock() - current.fetched_at < LIST_SESSION_MAX_AGE_S
            ):
                return current.token
            token = await self._open_session(priority)
            self.http.list_session = ListSession(token=token, fetched_at=self.clock())
            return token

    async def _open_session(self, priority: Priority) -> str:
        token: str | None = None
        try:
            # The page carries GeM's bot-defense loader, so it is not run through the bot-page
            # check (which would open the circuit for the list request too). Only the token is used.
            result = await self.http.fetch(
                f"{self.base_url}/all-bids",
                headers=session_headers(self.base_url, self.http.settings.gem_user_agent),
                priority=priority,
                max_bytes=SESSION_PAGE_MAX_BYTES,
                allow_html=True,
                page_checks=False,
            )
            token = extract_list_csrf(result.body.decode("utf-8", errors="ignore"))
        except FetchError as exc:
            if exc.code == "circuit_open":
                raise
            log.warning("GeM list session page failed", extra={"error_code": exc.code})
        token = token or self._jar_token()
        if token:
            return token
        log.warning("GeM list session has no CSRF token; using the fallback token")
        self.http.client().cookies.set(CSRF_COOKIE, FALLBACK_CSRF, domain=self.host)
        return FALLBACK_CSRF

    def _jar_token(self) -> str | None:
        for cookie in self.http.client().cookies.jar:
            domain = cookie.domain.lstrip(".")
            if (
                cookie.name == CSRF_COOKIE
                and cookie.value
                and (self.host == domain or self.host.endswith("." + domain))
            ):
                return cookie.value
        return None

    async def _send(self, payload: dict[str, Any], token: str, priority: Priority) -> ListPage:
        result = await self.http.fetch(
            f"{self.base_url}/all-bids-data",
            method="POST",
            headers=list_headers(self.base_url, self.http.settings.gem_user_agent),
            data=list_form(payload, token),
            priority=priority,
            max_bytes=LIST_MAX_BYTES,
            expect_json=True,
            lane=LIST_LANE,
        )
        try:
            body = json.loads(result.body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FetchError("list_not_json", retryable=True) from exc
        return parse_list_response(body)

    async def _post(self, payload: dict[str, Any], priority: Priority) -> ListPage:
        token = await self._session_token(priority)
        try:
            return await self._send(payload, token, priority)
        except FetchError as exc:
            if exc.code not in SESSION_RETRY_CODES:
                raise
            log.info("GeM rejected the list session; refreshing once", extra={"error_code": exc.code})
        token = await self._session_token(priority, rejected=token)
        return await self._send(payload, token, priority)

    async def page(
        self, page: int, sort: ListSort = "Bid-End-Date-Oldest", priority: Priority = Priority.CATALOG
    ) -> ListPage:
        return await self._post(list_payload(page, sort), priority)

    async def lookup_bid(
        self, bid_number: str, priority: Priority = Priority.INTERACTIVE
    ) -> dict[str, Any] | None:
        """Exact bid lookup: page 1 with searchBid set to the bid number."""
        listing = await self._post(list_payload(1, search_bid=bid_number), priority)
        wanted = normalize_bid_number(bid_number)
        for doc in listing.docs:
            if normalize_bid_number(doc.get("b_bid_number")) == wanted:
                return doc
        return None


__all__ = ["GemListClient", "SchemaDriftError"]
