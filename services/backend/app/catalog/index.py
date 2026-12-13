"""Load the served vector index from SQLite."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import numpy as np

from app.db.database import get_setting
from app.search.vectors import build_snapshot

if TYPE_CHECKING:
    from app.container import Container

log = logging.getLogger(__name__)


def load_served_index(container: Container) -> bool:
    """Build the in-memory matrix for the current catalog_version. Returns True when loaded."""
    embedder = container.embedder
    with container.db.read() as conn:
        version = int(get_setting(conn, "catalog_version") or 0)
        if version == 0:
            return False
        rows = conn.execute(
            "SELECT e.bid_number, e.vector, e.dimensions, e.model_id FROM embeddings e "
            "JOIN tenders t ON t.bid_number = e.bid_number WHERE t.is_open = 1 "
            "ORDER BY e.bid_number"
        ).fetchall()
        revision = get_setting(conn, "embedding_model_revision") or "unknown"
    if embedder is None:
        log.warning("embedding model not configured; vector search disabled")
        return False
    dims = embedder.dimensions
    usable = [r for r in rows if r["dimensions"] == dims and r["model_id"] == embedder.model_id]
    matrix = (
        np.frombuffer(b"".join(r["vector"] for r in usable), dtype=np.float32).reshape(-1, dims)
        if usable
        else np.zeros((0, dims), dtype=np.float32)
    )
    snapshot = build_snapshot(
        version, embedder.model_id, revision, [r["bid_number"] for r in usable], matrix.copy(), dims
    )
    container.vectors.swap(snapshot)
    log.info("vector index loaded", extra={"catalog_version": version, "rows": len(usable)})
    return True
