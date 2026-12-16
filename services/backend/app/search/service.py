"""Hybrid title/category search. No PDF download and no model call happens here."""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass

from app.db.database import Database, get_setting, iso, utcnow
from app.gem.listing import normalize_bid_number
from app.search.embedder import Embedder
from app.search.fusion import fuse, max_fused_score
from app.search.text import fts_match_expression, normalize_text
from app.search.vectors import VectorIndex

LEXICAL_TOP = 200
VECTOR_TOP = 200
BID_NUMBER = re.compile(r"GEM/[0-9]{4}/[BR]/[0-9]+")


@dataclass(frozen=True)
class SearchHit:
    row: sqlite3.Row
    hybrid_score: float
    read_state: str | None


@dataclass(frozen=True)
class SearchResult:
    catalog_version: int
    took_ms: int
    hits: list[SearchHit]


class SearchService:
    def __init__(self, db: Database, vectors: VectorIndex, embedder: Embedder | None) -> None:
        self._db = db
        self._vectors = vectors
        self._embedder = embedder

    def lexical(self, conn: sqlite3.Connection, query: str, limit: int = LEXICAL_TOP) -> list[str]:
        expression = fts_match_expression(query)
        if expression is None:
            return []
        rows = conn.execute(
            "SELECT bid_number FROM tender_fts WHERE tender_fts MATCH ? "
            "ORDER BY bm25(tender_fts, 0.0, 1.0, 0.6) LIMIT ?",
            (expression, limit),
        ).fetchall()
        return [str(r[0]) for r in rows]

    def search(self, query: str, limit: int) -> SearchResult:
        started = time.perf_counter()
        # Bid numbers are identifiers, not semantic queries. The FTS bid_number
        # column is unindexed. Reuse normal hydration for expiry and read state.
        identifier = re.sub(r"\s*/\s*", "/", normalize_bid_number(query) or "")
        exact = BID_NUMBER.fullmatch(identifier) is not None
        normalized = normalize_text(query)
        # Embed once outside the transaction. A refresh can publish while this runs.
        before = self._vectors.snapshot
        query_vector = (
            self._embedder.embed_query(normalized)
            if not exact and self._embedder is not None and before and before.bid_numbers
            else None
        )
        now = iso(utcnow())
        with self._db.read() as conn:
            version = int(get_setting(conn, "catalog_version") or 0)
            snapshot = before if before and before.catalog_version == version else self._vectors.snapshot
            # Between the DB commit and matrix swap only the lexical index is current.
            # Never fuse a ranking from a different generation into this read snapshot.
            vector_ranked = (
                [bid for bid, _ in snapshot.top_k(query_vector, VECTOR_TOP)]
                if snapshot and snapshot.catalog_version == version and query_vector is not None
                else []
            )
            top = max_fused_score()
            fused = [(identifier, top)] if exact else fuse(self.lexical(conn, normalized), vector_ranked)
            hits: list[SearchHit] = []
            # Hydrate in fused order, skipping closed or expired rows.
            for start in range(0, len(fused), 100):
                chunk = fused[start : start + 100]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT t.*, CASE WHEN t.listing_revision = r.listing_revision THEN r.state END AS read_state FROM tenders t "
                    f"LEFT JOIN tender_reads r ON r.bid_number = t.bid_number "
                    f"WHERE t.bid_number IN ({placeholders}) AND t.is_open = 1 "
                    f"AND (t.end_at IS NULL OR t.end_at > ?)",
                    [bid for bid, _ in chunk] + [now],
                ).fetchall()
                by_bid = {r["bid_number"]: r for r in rows}
                for bid, score in chunk:
                    row = by_bid.get(bid)
                    if row is not None:
                        hits.append(SearchHit(row, round(min(score / top, 1.0), 4), row["read_state"]))
                        if len(hits) >= limit:
                            break
                if len(hits) >= limit:
                    break
        took = int((time.perf_counter() - started) * 1000)
        return SearchResult(catalog_version=version, took_ms=took, hits=hits)
