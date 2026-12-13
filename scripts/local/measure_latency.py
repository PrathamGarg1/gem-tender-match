"""Measure warm API latency against a running server (default: the local stack).

Times are taken by the client over loopback, so they include HTTP overhead and are an upper
bound on server time. Prints JSON with p50/p95 per endpoint.

    uv --directory services/backend run python ../../scripts/local/measure_latency.py
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections.abc import Callable

import httpx

QUERIES = [
    "solar street light",
    "cctv camera surveillance",
    "reverse osmosis plant",
    "desktop computer",
    "office chair",
    "water cooler",
]


def timed(fn: Callable[[], httpx.Response], runs: int, pause_s: float = 0.0) -> dict[str, float]:
    samples = []
    for _ in range(runs):
        time.sleep(pause_s)
        start = time.perf_counter()
        response = fn()
        samples.append((time.perf_counter() - start) * 1000)
        response.raise_for_status()
    samples.sort()
    return {
        "runs": runs,
        "p50_ms": round(statistics.median(samples), 1),
        "p95_ms": round(samples[max(0, int(len(samples) * 0.95) - 1)], 1),
        "max_ms": round(samples[-1], 1),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--runs", type=int, default=40)
    args = parser.parse_args()
    with httpx.Client(base_url=args.base_url, timeout=10) as http:
        time.sleep(61)
        for q in QUERIES:
            http.post("/v1/search", json={"query": q, "limit": 50}).raise_for_status()
        bid = http.get("/v1/tenders", params={"limit": 1}).json()["items"][0]["bid_number"]
        counter = iter(range(10**9))
        results = {
            "search_top50": timed(
                lambda: http.post(
                    "/v1/search", json={"query": QUERIES[next(counter) % len(QUERIES)], "limit": 50}
                ),
                args.runs,
                # Stays under the 60 per minute per-client search limit.
                pause_s=1.1,
            ),
            "feed": timed(lambda: http.get("/v1/tenders", params={"limit": 20}), args.runs),
            "tender_detail": timed(lambda: http.get(f"/v1/tenders/{bid}"), args.runs),
        }
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
