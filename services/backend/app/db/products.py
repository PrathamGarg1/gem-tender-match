"""Count active bids for the 32 illustrated product groups without doing 32 searches."""

import json
import sqlite3
import time
from pathlib import Path
from threading import Lock
from weakref import WeakKeyDictionary

from app.db.database import Database, iso, utcnow

_GROUPS: dict[str, list[str]] = json.loads(Path(__file__).with_name("product_groups.json").read_text("utf-8"))
_BY_TITLE = {title.lower(): name for name, titles in _GROUPS.items() for title in titles}
_CACHE: WeakKeyDictionary[Database, tuple[int, float, dict[str, int]]] = WeakKeyDictionary()
_LOCK = Lock()


def product_counts(db: Database, conn: sqlite3.Connection, version: int) -> dict[str, int]:
    """Count known GeM titles. Semantic search can also return related titles."""
    with _LOCK:
        cached = _CACHE.get(db)
        now = time.monotonic()
        if cached and cached[0] == version and now < cached[1]:
            return cached[2]
        counts = dict.fromkeys(_GROUPS, 0)
        rows = conn.execute(
            "SELECT lower(trim(title)), COUNT(*) FROM tenders "
            "WHERE is_open=1 AND (end_at IS NULL OR end_at>?) "
            "AND lower(trim(title)) IN (SELECT value FROM json_each(?)) GROUP BY 1",
            (iso(utcnow()), json.dumps(list(_BY_TITLE))),
        )
        for title, number in rows:
            counts[_BY_TITLE[title]] += number
        _CACHE[db] = (version, now + 45, counts)
        return counts
