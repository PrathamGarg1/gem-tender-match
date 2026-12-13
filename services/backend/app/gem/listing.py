"""Exact GeM open-tender list contract: request shape, parsing and normalization.

Endpoint: POST https://bidplus.gem.gov.in/all-bids-data (live-verified 12 Dec 2026).
GeM publishes no stable API; every parse goes through this adapter and drift is
reported as schema errors instead of guessed around.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from app.search.text import normalize_text

IST = ZoneInfo("Asia/Kolkata")

ListSort = Literal["Bid-End-Date-Oldest", "Bid-Start-Date-Latest"]

# The all-bids page passes the CodeIgniter double-submit token inline to loadBids():
#   url: '.../all-bids-data', ... 'csrf_bd_gem_nk': '<32 hex>'
# It equals the csrf_gem_cookie cookie value set by the same response.
_LIST_CSRF = re.compile(
    r"all-bids-data['\"][\s\S]{0,300}?['\"]csrf_bd_gem_nk['\"]\s*:\s*['\"]([0-9a-f]{32})['\"]"
)


def session_headers(base_url: str, user_agent: str) -> dict[str, str]:
    """Browser-like headers for GET /all-bids, which sets the session cookies and CSRF token."""
    return {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-IN,en;q=0.9",
        "User-Agent": user_agent,
    }


def extract_list_csrf(html: str) -> str | None:
    match = _LIST_CSRF.search(html)
    return match.group(1) if match else None


def list_headers(base_url: str, user_agent: str) -> dict[str, str]:
    """Headers for POST /all-bids-data. Cookies come from the client's cookie jar."""
    return {
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Origin": base_url,
        "Referer": f"{base_url}/all-bids",
        "X-Requested-With": "XMLHttpRequest",
        "User-Agent": user_agent,
    }


def list_payload(page: int, sort: ListSort = "Bid-End-Date-Oldest", search_bid: str = "") -> dict[str, Any]:
    if page < 1:
        raise ValueError("page is one-based")
    return {
        "page": page,
        "param": {"searchBid": search_bid, "searchType": "fullText"},
        "filter": {
            "bidStatusType": "ongoing_bids",
            "byType": "all",
            "highBidValue": "",
            "byEndDate": {"from": "", "to": ""},
            "sort": sort,
        },
    }


def list_form(payload: dict[str, Any], csrf_token: str) -> dict[str, str]:
    """Form fields: compact JSON payload plus the CSRF token matching the csrf_gem_cookie cookie."""
    return {
        "payload": json.dumps(payload, separators=(",", ":")),
        "csrf_bd_gem_nk": csrf_token,
    }


class SchemaDriftError(ValueError):
    """The list response no longer has the documented shape."""


@dataclass(frozen=True)
class ListPage:
    docs: list[dict[str, Any]]
    num_found: int
    start: int


def parse_list_response(body: Any) -> ListPage:
    try:
        inner = body["response"]["response"]
        docs = inner["docs"]
        num_found = int(_scalar(inner["numFound"]))
        start = int(_scalar(inner.get("start", 0)) or 0)
    except (KeyError, TypeError, ValueError) as exc:
        raise SchemaDriftError("expected body.response.response.{docs,numFound,start}") from exc
    if not isinstance(docs, list):
        raise SchemaDriftError("docs is not a list")
    return ListPage(docs=[d for d in docs if isinstance(d, dict)], num_found=num_found, start=start)


def _scalar(value: Any) -> Any:
    """GeM fields may be scalars or one-element arrays."""
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _text(value: Any) -> str | None:
    value = _scalar(value)
    if value is None:
        return None
    text = normalize_text(str(value))
    return text or None


def _int(value: Any) -> int | None:
    value = _scalar(value)
    if value is None or value == "":
        return None
    try:
        return int(float(str(value).replace(",", "")))
    except ValueError:
        return None


def _bool(value: Any) -> bool | None:
    value = _scalar(value)
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "y"):
        return True
    if text in ("0", "false", "no", "n"):
        return False
    return None


def normalize_bid_number(value: Any) -> str | None:
    text = _text(value)
    if not text:
        return None
    return text.replace("\\/", "/").replace("\\", "/").strip().upper()


def parse_end_at(value: Any, *, naive_is_ist: bool = True, z_is_ist_wallclock: bool = False) -> str | None:
    raw = _text(value)
    if not raw:
        return None
    candidate = raw.replace(" ", "T") if "T" not in raw and ":" in raw and "-" in raw[:10] else raw
    try:
        if z_is_ist_wallclock and candidate.endswith("Z"):
            dt = datetime.fromisoformat(candidate[:-1]).replace(tzinfo=IST)
        else:
            dt = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        for fmt in ("%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M"):
            try:
                dt = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST if naive_is_ist else UTC)
    return dt.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class TenderRow:
    bid_number: str
    b_id: str | None
    parent_b_id: str | None
    title: str
    category: str | None
    quantity: int | None
    ministry: str | None
    department: str | None
    end_at: str | None
    goods: bool | None
    custom_item: bool | None
    high_value: bool | None

    @property
    def listing_revision(self) -> str:
        """Deterministic revision of the non-user listing fields. Used for state comparison only."""
        fields = [self.b_id, self.parent_b_id, self.end_at, self.title, self.category, self.quantity]
        raw = json.dumps(fields, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    @property
    def search_input(self) -> tuple[str, str | None]:
        return self.title, self.category

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_json(cls, raw: str) -> TenderRow:
        return cls(**json.loads(raw))


def normalize_row(doc: dict[str, Any], *, z_is_ist_wallclock: bool = False) -> TenderRow | None:
    """Return a normalized row, or None when the bid number is missing (a schema error)."""
    bid_number = normalize_bid_number(doc.get("b_bid_number"))
    if not bid_number:
        return None
    category = _text(doc.get("b_category_name")) or _text(doc.get("bd_category_name"))
    title = _text(doc.get("bbt_title")) or category or bid_number
    b_type = _int(doc.get("b_type"))
    return TenderRow(
        bid_number=bid_number,
        b_id=_text(doc.get("id")) or _text(doc.get("b_id")),
        parent_b_id=_text(doc.get("b_id_parent")),
        title=title,
        category=category,
        quantity=_int(doc.get("b_total_quantity")),
        ministry=_text(doc.get("ba_official_details_minName")),
        department=_text(doc.get("ba_official_details_deptName")),
        end_at=parse_end_at(doc.get("final_end_date_sort"), z_is_ist_wallclock=z_is_ist_wallclock),
        goods=None if b_type is None else b_type == 0,
        custom_item=_bool(doc.get("b_is_custom_item")),
        high_value=_bool(doc.get("is_high_value")),
    )
