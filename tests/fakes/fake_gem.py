"""Local fake GeM HTTP server. Test-only.

Implements the exact contract the backend depends on:
- POST /all-bids-data (strict header/form checks, pagination, moving numFound, exact bid lookup)
- GET /showbidDocument/{b_id} (PDF bytes, reverse-auction empty/HTML documents)
- arbitrary attachment paths, redirects, bot pages and transient failures
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

PAGE_SIZE = 10
BOT_HTML = b"<html><head><title>Access Denied</title></head><body>Please complete the CAPTCHA</body></html>"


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
    "cookie": "csrf_gem_cookie=dummy",
    "x-requested-with": "XMLHttpRequest",
}


def create_fake_gem(state: FakeGemState) -> Starlette:
    async def all_bids(request: Request) -> Response:
        state.request_log.append(("POST", "/all-bids-data"))
        if state.bot_mode:
            return Response(BOT_HTML, media_type="text/html")
        headers = {k.lower(): v for k, v in request.headers.items()}
        ok = all(headers.get(k) == v for k, v in REQUIRED_HEADERS.items())
        ok = ok and headers.get("content-type", "").startswith("application/x-www-form-urlencoded")
        ok = ok and headers.get("referer", "").endswith("/all-bids") and "origin" in headers
        form = await request.form()
        ok = ok and form.get("csrf_bd_gem_nk") == "dummy"
        if not ok:
            state.header_violations += 1
            return Response(b"<html>Invalid request</html>", status_code=403, media_type="text/html")
        payload = json.loads(str(form.get("payload")))
        page = int(payload["page"])
        if state.fail_list_pages.get(page, 0) > 0:
            state.fail_list_pages[page] -= 1
            return Response(b"upstream error", status_code=503)
        if state.malformed_list:
            return JSONResponse({"response": {"unexpected": []}})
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
        return JSONResponse(body)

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
            Route("/all-bids-data", all_bids, methods=["POST"]),
            Route("/{path:path}", document, methods=["GET"]),
        ]
    )


def _scalar(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value
