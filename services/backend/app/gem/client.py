"""Typed GeM list client built on the exact all-bids-data contract."""

from __future__ import annotations

import json
from typing import Any

from app.gem.http import FetchError, GemHttp
from app.gem.limiter import Priority
from app.gem.listing import (
    ListPage,
    ListSort,
    SchemaDriftError,
    list_form,
    list_headers,
    list_payload,
    normalize_bid_number,
    parse_list_response,
)

LIST_MAX_BYTES = 5_000_000


class GemListClient:
    def __init__(self, http: GemHttp) -> None:
        self.http = http
        self.base_url = http.settings.gem_bidplus_base_url.rstrip("/")

    async def _post(self, payload: dict[str, Any], priority: Priority) -> ListPage:
        result = await self.http.fetch(
            f"{self.base_url}/all-bids-data",
            method="POST",
            headers=list_headers(self.base_url, self.http.settings.gem_user_agent),
            data=list_form(payload),
            priority=priority,
            max_bytes=LIST_MAX_BYTES,
        )
        try:
            body = json.loads(result.body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FetchError("list_not_json", retryable=True) from exc
        return parse_list_response(body)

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
