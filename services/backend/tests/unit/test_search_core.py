from __future__ import annotations

import sqlite3
import threading

import numpy as np
import pytest

from app.search.embedder import normalize_rows
from app.search.fusion import fuse
from app.search.text import fts_match_expression, query_tokens
from app.search.vectors import VectorIndex, VectorIndexError, build_snapshot


def test_short_acronyms_are_whole_tokens() -> None:
    assert query_tokens("  RO   plant ") == ["ro", "plant"]
    assert fts_match_expression("RO plant") == '"ro" OR "plant"*'
    assert fts_match_expression("UPS AC") == '"ups" OR "ac"'
    assert fts_match_expression("!!") is None


def test_fts_syntax_cannot_be_injected() -> None:
    expr = fts_match_expression('ro" OR title:* NEAR(')
    assert expr is not None
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE t USING fts5(title)")
    conn.execute("INSERT INTO t VALUES ('ro plant')")
    conn.execute("SELECT * FROM t WHERE t MATCH ?", (expr,)).fetchall()


def test_ro_does_not_match_inside_longer_words() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE t USING fts5(title, tokenize='unicode61 remove_diacritics 2')")
    for title in ("RO Plant 500 LPH", "Hydrochloric acid", "Macro pipette", "Ro-water filter", "Robot kit"):
        conn.execute("INSERT INTO t VALUES (?)", (title,))
    expr = fts_match_expression("RO")
    hits = {r[0] for r in conn.execute("SELECT title FROM t WHERE t MATCH ?", (expr,))}
    assert hits == {"RO Plant 500 LPH", "Ro-water filter"}


def test_weighted_rrf_formula() -> None:
    fused = dict(fuse(["a", "b"], ["b", "c"]))
    assert fused["a"] == pytest.approx(0.45 / 61)
    assert fused["b"] == pytest.approx(0.45 / 62 + 0.55 / 61)
    assert fused["c"] == pytest.approx(0.55 / 62)
    assert next(k for k, _ in fuse(["a", "b"], ["b", "c"])) == "b"


def test_rrf_missing_ranks_contribute_zero_and_ties_are_deterministic() -> None:
    fused = fuse(["x"], ["y"])
    assert [k for k, _ in fused] == ["y", "x"]  # vector weight is larger
    assert fuse([], []) == []


def _matrix(n: int) -> np.ndarray:
    rng = np.random.default_rng(1)
    return normalize_rows(rng.normal(size=(n, 384)).astype(np.float32))


def test_snapshot_validation() -> None:
    m = _matrix(3)
    build_snapshot(1, "m", "r", ["a", "b", "c"], m, 384)
    with pytest.raises(VectorIndexError):
        build_snapshot(1, "m", "r", ["a", "b"], m, 384)
    with pytest.raises(VectorIndexError):
        build_snapshot(1, "m", "r", ["a", "a", "c"], m, 384)
    bad = m.copy()
    bad[0] *= 2
    with pytest.raises(VectorIndexError):
        build_snapshot(1, "m", "r", ["a", "b", "c"], bad, 384)
    nan = m.copy()
    nan[1, 0] = np.nan
    with pytest.raises(VectorIndexError):
        build_snapshot(1, "m", "r", ["a", "b", "c"], nan, 384)


def test_atomic_swap_readers_see_whole_snapshots() -> None:
    index = VectorIndex()
    v1 = build_snapshot(1, "m", "r", [f"v1-{i}" for i in range(50)], _matrix(50), 384)
    v2 = build_snapshot(2, "m", "r", [f"v2-{i}" for i in range(80)], _matrix(80), 384)
    index.swap(v1)
    errors: list[str] = []
    stop = threading.Event()

    def reader() -> None:
        q = _matrix(1)[0]
        while not stop.is_set():
            snap = index.snapshot
            assert snap is not None
            hits = snap.top_k(q, 10)
            prefixes = {bid.split("-")[0] for bid, _ in hits}
            if len(prefixes) != 1 or snap.matrix.shape[0] != len(snap.bid_numbers):
                errors.append("mixed snapshot")

    threads = [threading.Thread(target=reader) for _ in range(4)]
    for t in threads:
        t.start()
    for _ in range(50):
        index.swap(v2)
        index._snapshot = v1  # simulate alternating versions under concurrent reads
    index.swap(v2)
    stop.set()
    for t in threads:
        t.join()
    assert not errors
    with pytest.raises(VectorIndexError):
        index.swap(v1)


def test_top_k_orders_by_cosine() -> None:
    m = _matrix(10)
    snap = build_snapshot(1, "m", "r", [str(i) for i in range(10)], m, 384)
    hits = snap.top_k(m[7], 3)
    assert hits[0][0] == "7"
    assert hits[0][1] == pytest.approx(1.0, abs=1e-5)
