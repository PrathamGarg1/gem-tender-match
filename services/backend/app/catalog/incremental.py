"""Bounded listing updates between full daily GeM reconciliations.

Partial results can add and update listings, never close unseen bids. Only the
full walk publishes a recovery archive. SQLite backs every served generation.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import numpy as np

from app.catalog.listings import upsert_listing
from app.db.database import get_setting, iso, parse_iso, set_setting, utcnow
from app.gem.client import GemListClient
from app.gem.http import FetchError
from app.gem.limiter import Priority
from app.gem.listing import ListSort, SchemaDriftError, TenderRow, normalize_row, parse_end_at
from app.search.text import index_input
from app.search.vectors import VectorSnapshot, build_snapshot

if TYPE_CHECKING:
    from app.container import Container

log = logging.getLogger(__name__)
LATEST_PAGES = 220
CLOSING_PAGES = 40
EXPIRY_CHECKS = 160


def _available(conn: sqlite3.Connection, snapshot: VectorSnapshot) -> bool:
    return (
        int(get_setting(conn, "catalog_version") or 0) == snapshot.catalog_version
        and conn.execute(
            "SELECT 1 FROM catalog_runs WHERE status IN ('running','cancelling') LIMIT 1"
        ).fetchone()
        is None
    )


def _publish(
    c: Container, base: VectorSnapshot, incoming: dict[str, TenderRow], cursor: str, started: str
) -> int:
    # Run the CPU work off the event loop. A full walk always takes priority.
    embedder = c.embedder
    assert embedder is not None
    if (embedder.model_id, embedder.model_revision) != (base.model_id, base.model_revision):
        raise ValueError("catalog model changed, full refresh required")
    with c.db.read() as conn:
        if not _available(conn, base):
            return 0
        existing = {
            r["bid_number"]: r
            for r in conn.execute(
                "SELECT t.bid_number,t.listing_revision,t.is_open,t.ministry,t.department,e.input_text "
                "FROM tenders t LEFT JOIN embeddings e ON e.bid_number=t.bid_number "
                "WHERE t.bid_number IN (SELECT value FROM json_each(?))",
                (json.dumps(list(incoming)),),
            )
        }
    changed: dict[str, TenderRow] = {}
    embed: dict[str, str] = {}
    for bid, row in incoming.items():
        old = existing.get(bid)
        text = index_input(row.title, row.category)
        if bid not in base.positions or old is None or old["input_text"] != text:
            embed[bid] = text
        elif (
            old["is_open"]
            and old["listing_revision"] == row.listing_revision
            and old["ministry"] == row.ministry
            and old["department"] == row.department
        ):
            continue
        changed[bid] = row

    version = base.catalog_version + 1
    if changed:
        bids = list(base.bid_numbers)
        matrix = base.matrix
        if embed:
            vectors = embedder.embed_documents(list(embed.values()))
            new = [bid for bid in embed if bid not in base.positions]
            matrix = np.empty((len(bids) + len(new), embedder.dimensions), dtype=np.float32)
            matrix[: len(bids)] = base.matrix
            for i, bid in enumerate(embed):
                if bid in base.positions:
                    matrix[base.positions[bid]] = vectors[i]
                else:
                    matrix[len(bids)] = vectors[i]
                    bids.append(bid)
        snapshot = build_snapshot(
            version, base.model_id, base.model_revision, bids, matrix, embedder.dimensions
        )
    with c.db.write() as conn:
        if not _available(conn, base):
            return 0
        if changed:
            now = iso(utcnow())
            for row in changed.values():
                upsert_listing(conn, row, version, now)
            conn.executemany(
                "INSERT OR REPLACE INTO embeddings "
                "(bid_number,model_id,dimensions,vector,input_text,catalog_version,updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                [
                    (
                        bid,
                        base.model_id,
                        embedder.dimensions,
                        matrix[snapshot.positions[bid]].tobytes(),
                        text,
                        version,
                        now,
                    )
                    for bid, text in embed.items()
                ],
            )
            # FTS5 bid_number is UNINDEXED. One scan per publication, not per bid.
            conn.execute(
                "DELETE FROM tender_fts WHERE bid_number IN (SELECT value FROM json_each(?))",
                (json.dumps(list(changed)),),
            )
            conn.executemany(
                "INSERT INTO tender_fts(bid_number,title,category) VALUES (?,?,?)",
                [(r.bid_number, r.title, r.category or "") for r in changed.values()],
            )
            size = len(snapshot.bid_numbers)
            if (
                conn.execute("SELECT count(*) FROM tender_fts").fetchone()[0] != size
                or conn.execute("SELECT count(*) FROM tenders WHERE is_open=1").fetchone()[0] != size
            ):
                raise ValueError("incremental index mismatch")
            set_setting(conn, "catalog_version", str(version))
            set_setting(conn, "index_version", f"{version}:{base.model_id}@{base.model_revision[:12]}")
        set_setting(conn, "catalog_expiry_cursor", cursor)
        set_setting(conn, "last_incremental_at", started)
    if changed:
        c.vectors.swap(snapshot)
    return len(changed)


async def update_listings(c: Container, now: datetime) -> int:
    """Recheck recent starts, imminent closings and automatic extensions."""
    base = c.vectors.snapshot
    if c.gem is None or base is None or c.embedder is None:
        return 0
    with c.db.read() as conn:
        if not _available(conn, base):
            return 0
        full = get_setting(conn, "last_successful_refresh_at")
        if not full:
            return 0
        # Cover changes during the full walk. Start times can be in the future
        # for auctions, so stopping at the first familiar page loses new bids.
        previous = get_setting(conn, "last_incremental_at")
        baseline = iso(parse_iso(full) - timedelta(hours=1))
        since = iso(parse_iso(previous or baseline) - timedelta(minutes=30))
        cursor = get_setting(conn, "catalog_expiry_cursor") or json.dumps([baseline, ""])
        end, bid = json.loads(cursor)
        expired = conn.execute(
            "SELECT end_at,bid_number FROM tenders WHERE is_open=1 AND (end_at,bid_number) > (?,?) "
            "AND end_at<=? ORDER BY end_at,bid_number LIMIT ?",
            (end, bid, iso(now - timedelta(minutes=1)), EXPIRY_CHECKS),
        ).fetchall()

    client = GemListClient(c.gem)
    rows: dict[str, TenderRow] = {}
    ist = c.settings.gem_end_date_z_is_ist
    started = iso(now)
    until = iso(now + timedelta(minutes=15))

    async def collect(sort: ListSort, cap: int) -> None:
        latest = sort == "Bid-Start-Date-Latest"
        for page in range(1, cap + 1):
            listing = await client.page(page, sort)
            if not listing.docs:
                if page == 1:
                    raise SchemaDriftError("empty incremental listing")
                return
            beyond = True
            for doc in listing.docs:
                row = normalize_row(doc, z_is_ist_wallclock=ist)
                if row is None or not row.end_at:
                    raise SchemaDriftError("incomplete incremental listing")
                if row.end_at > started:
                    rows[row.bid_number] = row
                if latest:
                    start = parse_end_at(doc.get("final_start_date_sort"), z_is_ist_wallclock=ist)
                    beyond = beyond and bool(start and start < since)
                else:
                    beyond = beyond and row.end_at > until
            if beyond or listing.start + len(listing.docs) >= listing.num_found:
                return
        log.warning("bounded GeM listing scan reached its page limit", extra={"sort": sort})

    await collect("Bid-Start-Date-Latest", LATEST_PAGES)
    await collect("Bid-End-Date-Oldest", CLOSING_PAGES)
    for end, bid in expired:
        if bid not in rows:
            try:
                doc = await client.lookup_bid(bid, priority=Priority.CATALOG)
            except FetchError as exc:
                # GeM returns HTTP 404 when an expired ID has left ongoing
                # bids. Only this exact lookup, after both successful listing
                # scans, can treat 404 as an ordinary negative result.
                if exc.status == 404:
                    doc = None
                else:
                    # Keep the cursor before the failed ID. The next scheduled
                    # check resumes there without losing verified new starts.
                    log.warning("deadline check deferred", extra={"error_code": exc.code})
                    break
            if doc is not None:
                row = normalize_row(doc, z_is_ist_wallclock=ist)
                if row is None or row.bid_number != bid or not row.end_at:
                    raise SchemaDriftError("invalid deadline recheck")
                if row.end_at > started:
                    rows[bid] = row
        cursor = json.dumps([end, bid])
    publication = asyncio.create_task(asyncio.to_thread(_publish, c, base, rows, cursor, started))
    try:
        count = await asyncio.shield(publication)
    except asyncio.CancelledError:
        # Wait for any in-flight DB transaction before shutting down SQLite.
        await publication
        raise
    log.info(
        "incremental GeM check finished", extra={"seen": len(rows), "changed": count, "expired": len(expired)}
    )
    return count
