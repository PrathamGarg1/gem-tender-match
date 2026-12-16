"""Tender catalog queries."""

from __future__ import annotations

import base64
import json
import sqlite3
from datetime import datetime
from typing import Literal

from app.api.models import SearchCandidate, TenderSummary
from app.db.database import get_setting, iso, parse_iso, utcnow
from app.jobs.states import public_status

FeedSort = Literal["closing_soon", "newest"]


def _dt(value: str | None) -> datetime | None:
    return parse_iso(value) if value else None


def summary_from_row(row: sqlite3.Row, read_state: str | None = None) -> TenderSummary:
    return TenderSummary(
        bid_number=row["bid_number"],
        b_id=row["b_id"],
        title=row["title"],
        category=row["category"],
        quantity=row["quantity"],
        ministry=row["ministry"],
        department=row["department"],
        end_at=_dt(row["end_at"]),
        is_open=bool(row["is_open"]) and (row["end_at"] is None or parse_iso(row["end_at"]) > utcnow()),
        read_status=public_status(read_state),
    )


def candidate_from_row(row: sqlite3.Row, score: float, read_state: str | None) -> SearchCandidate:
    return SearchCandidate(
        bid_number=row["bid_number"],
        b_id=row["b_id"],
        title=row["title"],
        category=row["category"],
        quantity=row["quantity"],
        ministry=row["ministry"],
        department=row["department"],
        end_at=_dt(row["end_at"]),
        hybrid_score=score,
        read_status=public_status(read_state),
    )


def encode_cursor(sort: FeedSort, key: str, bid_number: str) -> str:
    raw = json.dumps([sort, key, bid_number], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str, sort: FeedSort) -> tuple[str, str]:
    padded = cursor + "=" * (-len(cursor) % 4)
    data = json.loads(base64.urlsafe_b64decode(padded.encode()))
    if not isinstance(data, list) or len(data) != 3 or data[0] != sort:
        raise ValueError("cursor does not match sort")
    return str(data[1]), str(data[2])


def feed_page(
    conn: sqlite3.Connection, sort: FeedSort, limit: int, cursor: str | None, now_iso: str
) -> tuple[list[TenderSummary], str | None]:
    params: list[object] = [now_iso]
    if sort == "closing_soon":
        order = "t.end_at ASC, t.bid_number ASC"
        key_col = "COALESCE(t.end_at, '9999')"
        cmp = ">"
    else:
        order = "t.first_seen_at DESC, t.bid_number DESC"
        key_col = "t.first_seen_at"
        cmp = "<"
    where = "t.is_open = 1 AND (t.end_at IS NULL OR t.end_at > ?)"
    if cursor:
        key, bid = decode_cursor(cursor, sort)
        where += f" AND ({key_col}, t.bid_number) {cmp} (?, ?)"
        params += [key, bid]
    if sort == "closing_soon":
        order = "COALESCE(t.end_at, '9999') ASC, t.bid_number ASC"
    params.append(limit + 1)
    rows = conn.execute(
        f"SELECT t.*, CASE WHEN t.listing_revision = r.listing_revision THEN r.state END AS read_state, {key_col} AS sort_key FROM tenders t "
        f"LEFT JOIN tender_reads r ON r.bid_number = t.bid_number "
        f"WHERE {where} ORDER BY {order} LIMIT ?",
        params,
    ).fetchall()
    items = [summary_from_row(r, r["read_state"]) for r in rows[:limit]]
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        next_cursor = encode_cursor(sort, str(last["sort_key"]), last["bid_number"])
    return items, next_cursor


def catalog_meta(conn: sqlite3.Connection) -> tuple[int, datetime | None]:
    version = int(get_setting(conn, "catalog_version") or 0)
    refreshed = get_setting(conn, "last_incremental_at") or get_setting(conn, "last_successful_refresh_at")
    return version, _dt(refreshed)


def open_count(conn: sqlite3.Connection) -> int:
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM tenders WHERE is_open = 1 AND (end_at IS NULL OR end_at > ?)",
            (iso(utcnow()),),
        ).fetchone()[0]
    )
