"""Listing writes shared by full and incremental catalog publications."""

import sqlite3

from app.gem.listing import TenderRow


def upsert_listing(conn: sqlite3.Connection, tender: TenderRow, version: int, now: str) -> None:
    conn.execute(
        "INSERT INTO tenders (bid_number, b_id, parent_b_id, title, category, quantity, ministry, "
        "department, end_at, goods, custom_item, high_value, is_open, listing_revision, catalog_version, "
        "first_seen_at, last_seen_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?,?) "
        "ON CONFLICT(bid_number) DO UPDATE SET b_id = excluded.b_id, parent_b_id = excluded.parent_b_id, "
        "title = excluded.title, category = excluded.category, quantity = excluded.quantity, "
        "ministry = excluded.ministry, department = excluded.department, end_at = excluded.end_at, "
        "goods = excluded.goods, custom_item = excluded.custom_item, high_value = excluded.high_value, "
        "is_open = 1, catalog_version = excluded.catalog_version, last_seen_at = excluded.last_seen_at, "
        "updated_at = CASE WHEN tenders.listing_revision = excluded.listing_revision "
        "THEN tenders.updated_at ELSE excluded.updated_at END, "
        "listing_revision = excluded.listing_revision",
        (
            tender.bid_number,
            tender.b_id,
            tender.parent_b_id,
            tender.title,
            tender.category,
            tender.quantity,
            tender.ministry,
            tender.department,
            tender.end_at,
            _flag(tender.goods),
            _flag(tender.custom_item),
            _flag(tender.high_value),
            tender.listing_revision,
            version,
            now,
            now,
            now,
        ),
    )


def _flag(value: bool | None) -> int | None:
    return None if value is None else int(value)
