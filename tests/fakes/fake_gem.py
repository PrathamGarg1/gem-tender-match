"""Local fake GeM HTTP server. Test-only.

Implements the exact contract the backend depends on:
- GET /all-bids (session cookies and the inline csrf_bd_gem_nk token, like GeM's page)
- POST /all-bids-data (strict header, cookie and token checks, pagination, moving numFound,
  exact bid lookup). Like GeM, the JSON is labelled text/html by default. Records concurrent
  list requests and can add latency, answer 429 or hold a page open.
- GET /showbidDocument/{b_id} (PDF bytes, reverse-auction empty/HTML documents)
- arbitrary attachment paths, redirects, bot pages and transient failures
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

PAGE_SIZE = 10
BOT_HTML = b"<html><head><title>Access Denied</title></head><body>Please complete the CAPTCHA</body></html>"
GEM_LIST_CONTENT_TYPE = "text/html; charset=UTF-8"
# Shape of GeM's all-bids page: bot-defense loader, a noscript notice, and the token inline in loadBids().
SESSION_PAGE = """<!DOCTYPE html><html><head><title>All Bids</title>
<script src="/TSPD/?type=18"></script></head><body>
<noscript>Please enable JavaScript to view the page content.</noscript>
<script>
function initBids() {{ window.param = {{}}; loadBids(1); }}
function loadBids(page) {{
  $.ajax({{
    url: '{base}/all-bids-data',
    type: 'POST',
    dataType: 'json',
    data: {{'payload': JSON.stringify({{page: page, param: window.param, filter: window.filter}}),
           'csrf_bd_gem_nk': '{token}'}}
  }});
}}
</script></body></html>"""


@dataclass
class FakeDocument:
    body: bytes
    content_type: str = "application/octet-stream"
    status: int = 200
    redirect_to: str | None = None
    headers: dict[str, str] = field(default_factory=dict)


@dataclass
class FakeGemState:
    docs: list[dict[str, Any]] = field(default_factory=list)
    documents: dict[str, FakeDocument] = field(default_factory=dict)
    fail_list_pages: dict[int, int] = field(default_factory=dict)
    bot_mode: bool = False
    num_found_bonus: int = 0
    drop_after_page: dict[int, list[str]] = field(default_factory=dict)
    request_log: list[tuple[str, str]] = field(default_factory=list)
    header_violations: int = 0
    malformed_list: bool = False
    list_content_type: str = GEM_LIST_CONTENT_TYPE
    issued_tokens: list[str] = field(default_factory=list)
    revoked_tokens: set[str] = field(default_factory=set)
    session_page_has_token: bool = True
    session_sets_cookie: bool = True
    accept_dummy_csrf: bool = False
    list_delay_s: float = 0.0
    throttle_list_pages: dict[int, int] = field(default_factory=dict)
    # Answer 429 to any list request that arrives while more than this many are in flight.
    throttle_above_in_flight: int | None = None
    list_retry_after: str | None = "1"
    # Pages that never answer until the set is emptied: a walk "crashes" with them in flight.
    hold_list_pages: set[int] = field(default_factory=set)
    list_in_flight: int = 0
    max_list_in_flight: int = 0
    # (page, monotonic arrival time, list requests in flight including this one, status)
    list_arrivals: list[tuple[int, float, int, int]] = field(default_factory=list)

    def revoke_tokens(self) -> None:
        self.revoked_tokens.update(self.issued_tokens)

    def add_tender(self, **fields: Any) -> dict[str, Any]:
        self.docs.append(fields)
        return fields


def make_doc(
    n: int,
    title: str,
    category: str,
    *,
    end_at: str = "2030-01-15T09:30:00Z",
    b_id: str | None = None,
    parent: str | None = None,
    quantity: int | None = 5,
    as_arrays: bool = False,
) -> dict[str, Any]:
    """A list row in GeM's shape. as_arrays wraps values in one-element arrays like Solr does."""
    doc: dict[str, Any] = {
        "b_bid_number": f"GEM\\/2026\\/B\\/{7000000 + n}",
        "bbt_title": title,
        "b_category_name": category,
        "id": b_id or str(9000000 + n),
        "b_total_quantity": quantity,
        "ba_official_details_minName": "Ministry Of Jal Shakti",
        "ba_official_details_deptName": "Department Of Water Resources",
        "final_end_date_sort": end_at,
        "b_type": 0,
        "b_is_custom_item": 0,
        "is_high_value": "false",
        "some_new_unknown_field": {"nested": True},
    }
    if parent:
        doc["b_id_parent"] = parent
    if as_arrays:
        doc = {k: ([v] if not isinstance(v, dict) else v) for k, v in doc.items()}
    return doc


REQUIRED_HEADERS = {
    "accept": "application/json, text/javascript, */*; q=0.01",
    "x-requested-with": "XMLHttpRequest",
}


def create_fake_gem(state: FakeGemState) -> Starlette:
    def token_ok(cookie: str | None, form_token: object) -> bool:
        if not cookie or cookie != form_token:
            return False
        if cookie == "dummy":
            return state.accept_dummy_csrf
        return cookie in state.issued_tokens and cookie not in state.revoked_tokens

    async def session_page(request: Request) -> Response:
        state.request_log.append(("GET", "/all-bids"))
        if state.bot_mode:
            return Response(BOT_HTML, media_type="text/html")
        token = secrets.token_hex(16)
        state.issued_tokens.append(token)
        base = f"{request.url.scheme}://{request.url.netloc}"
        page = SESSION_PAGE.format(base=base, token=token if state.session_page_has_token else "")
        response = Response(page.encode(), media_type="text/html; charset=UTF-8")
        if state.session_sets_cookie:
            response.set_cookie("csrf_gem_cookie", token, max_age=1200, httponly=True)
        return response

    async def all_bids(request: Request) -> Response:
        state.request_log.append(("POST", "/all-bids-data"))
        if state.bot_mode:
            return Response(BOT_HTML, media_type="text/html")
        headers = {k.lower(): v for k, v in request.headers.items()}
        ok = all(headers.get(k) == v for k, v in REQUIRED_HEADERS.items())
        ok = ok and headers.get("content-type", "").startswith("application/x-www-form-urlencoded")
        ok = ok and headers.get("referer", "").endswith("/all-bids") and "origin" in headers
        form = await request.form()
        ok = ok and token_ok(request.cookies.get("csrf_gem_cookie"), form.get("csrf_bd_gem_nk"))
        if not ok:
            state.header_violations += 1
            return Response(b"<html>Invalid request</html>", status_code=403, media_type="text/html")
        payload = json.loads(str(form.get("payload")))
        page = int(payload["page"])
        state.list_in_flight += 1
        state.max_list_in_flight = max(state.max_list_in_flight, state.list_in_flight)
        arrived, in_flight = time.monotonic(), state.list_in_flight
        try:
            limit = state.throttle_above_in_flight
            if limit is not None and in_flight > limit:
                await asyncio.sleep(state.list_delay_s)
                response = too_many_requests()
            else:
                response = await list_page(page, payload)
        finally:
            state.list_in_flight -= 1
        state.list_arrivals.append((page, arrived, in_flight, response.status_code))
        return response

    def too_many_requests() -> Response:
        headers = {"Retry-After": state.list_retry_after} if state.list_retry_after else {}
        return Response(b"Too Many Requests", status_code=429, headers=headers)

    async def list_page(page: int, payload: dict[str, Any]) -> Response:
        while page in state.hold_list_pages:
            await asyncio.sleep(0.01)
        if state.list_delay_s:
            await asyncio.sleep(state.list_delay_s)
        if state.throttle_list_pages.get(page, 0) > 0:
            state.throttle_list_pages[page] -= 1
            return too_many_requests()
        if state.fail_list_pages.get(page, 0) > 0:
            state.fail_list_pages[page] -= 1
            return Response(b"upstream error", status_code=503)
        if state.malformed_list:
            return JSONResponse({"response": {"unexpected": []}}, media_type=state.list_content_type)
        search_bid = payload["param"]["searchBid"]
        docs = state.docs
        if search_bid:
            wanted = search_bid.replace("/", "\\/")
            docs = [d for d in docs if _scalar(d.get("b_bid_number")) == wanted]
        if payload["filter"]["sort"] == "Bid-End-Date-Oldest":
            docs = sorted(docs, key=lambda d: str(_scalar(d.get("final_end_date_sort"))))
        else:
            docs = list(reversed(docs))
        start = (page - 1) * PAGE_SIZE
        chunk = docs[start : start + PAGE_SIZE]
        body = {
            "response": {
                "response": {
                    "numFound": len(docs) + state.num_found_bonus,
                    "start": start,
                    "docs": chunk,
                }
            }
        }
        for bid in state.drop_after_page.pop(page, []):
            state.docs = [d for d in state.docs if _scalar(d.get("b_bid_number")) != bid]
        return JSONResponse(body, media_type=state.list_content_type)

    async def document(request: Request) -> Response:
        path = request.url.path
        if request.url.query:
            path = f"{path}?{request.url.query}"
        state.request_log.append(("GET", path))
        if state.bot_mode:
            return Response(BOT_HTML, media_type="text/html")
        doc = state.documents.get(path)
        if doc is None:
            return Response(b"<html>Not found</html>", status_code=404, media_type="text/html")
        if doc.redirect_to:
            return RedirectResponse(doc.redirect_to, status_code=302)
        etag = doc.headers.get("ETag")
        if etag and request.headers.get("if-none-match") == etag:
            state.request_log.append(("304", path))
            return Response(status_code=304, headers={"ETag": etag})
        return Response(doc.body, status_code=doc.status, media_type=doc.content_type, headers=doc.headers)

    return Starlette(
        routes=[
            Route("/all-bids", session_page, methods=["GET"]),
            Route("/all-bids-data", all_bids, methods=["POST"]),
            Route("/{path:path}", document, methods=["GET"]),
        ]
    )


def _scalar(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value
