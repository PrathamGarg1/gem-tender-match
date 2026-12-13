"""Warm search latency at production catalog size, without GeM or a network.

Fills a temporary database with synthetic open tenders (FTS rows plus a unit-normalised vector
matrix) and times SearchService.search with the real pinned bge-small-en-v1.5 query embedder.
Vectors are random, so this measures cost, not relevance.

    uv --directory services/backend run python ../../scripts/local/bench_search_scale.py --tenders 60000
"""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from pathlib import Path

import numpy as np

from app.db.database import Database, iso, set_setting, utcnow
from app.search.embedder import FastEmbedEmbedder
from app.search.service import SearchService
from app.search.vectors import VectorIndex, build_snapshot

ROOT = Path(__file__).resolve().parents[2]
WORDS = [
    "supply",
    "installation",
    "commissioning",
    "ro",
    "plant",
    "water",
    "cooler",
    "solar",
    "street",
    "light",
    "cctv",
    "camera",
    "desktop",
    "computer",
    "office",
    "chair",
    "ups",
    "battery",
    "split",
    "ac",
    "air",
    "conditioner",
    "laboratory",
    "chemicals",
    "pipette",
    "pump",
    "motor",
    "cable",
    "transformer",
    "printer",
    "toner",
    "furniture",
    "steel",
    "almirah",
    "mattress",
    "medicine",
    "syringe",
]
QUERIES = ["solar street light", "cctv camera", "ro plant 500 lph", "office chair", "ups 5 kva battery"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenders", type=int, default=60000)
    parser.add_argument("--runs", type=int, default=100)
    parser.add_argument("--model-dir", type=Path, default=ROOT / ".local/models/bge-small-en-v1.5")
    args = parser.parse_args()

    embedder = FastEmbedEmbedder(args.model_dir, "BAAI/bge-small-en-v1.5", workers=1)
    rng = np.random.default_rng(7)
    now = iso(utcnow())
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "bench.db")
        db.migrate()
        bids = [f"GEM/2026/B/{i}" for i in range(args.tenders)]
        rows = []
        for i, bid in enumerate(bids):
            title = " ".join(rng.choice(WORDS, size=6))
            rows.append((bid, title, f"Category {i % 400}"))
        with db.write() as conn:
            conn.executemany(
                "INSERT INTO tenders (bid_number, title, category, is_open, listing_revision, catalog_version, "
                "first_seen_at, last_seen_at, updated_at) VALUES (?, ?, ?, 1, 'r1', 1, ?, ?, ?)",
                [(b, t, c, now, now, now) for b, t, c in rows],
            )
            conn.executemany("INSERT INTO tender_fts (bid_number, title, category) VALUES (?, ?, ?)", rows)
            set_setting(conn, "catalog_version", "1")
        matrix = rng.standard_normal((args.tenders, embedder.dimensions)).astype(np.float32)
        matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
        vectors = VectorIndex()
        vectors.swap(build_snapshot(1, "bench", "bench", bids, matrix, embedder.dimensions))
        service = SearchService(db, vectors, embedder)

        for q in QUERIES:
            service.search(q, 50)
        total, embed = [], []
        for i in range(args.runs):
            q = QUERIES[i % len(QUERIES)]
            start = time.perf_counter()
            embedder.embed_query(q)
            embed.append((time.perf_counter() - start) * 1000)
            start = time.perf_counter()
            result = service.search(q, 50)
            total.append((time.perf_counter() - start) * 1000)
            assert len(result.hits) == 50
    total.sort()
    embed.sort()
    print(
        json.dumps(
            {
                "tenders": args.tenders,
                "runs": args.runs,
                "search_p50_ms": round(statistics.median(total), 1),
                "search_p95_ms": round(total[int(len(total) * 0.95) - 1], 1),
                "query_embedding_p50_ms": round(statistics.median(embed), 1),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
