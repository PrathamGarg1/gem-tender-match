#!/usr/bin/env python3
"""Serve the fake GeM contract locally with a varied demo catalog. Never contacts GeM.

    cd services/backend
    uv run python ../../scripts/local/run_fake_gem.py --port 8090

Point the API at it with GEM_BIDPLUS_BASE_URL=http://127.0.0.1:8090 and
GEM_ALLOW_INSECURE_TEST_HOSTS=true (both refused in production).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))

import uvicorn  # noqa: E402
from fakes.catalog import seed_demo_catalog  # noqa: E402
from fakes.fake_gem import FakeGemState, create_fake_gem  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--per-family", type=int, default=6, help="tenders per product family (6 families)")
    args = parser.parse_args()
    state = FakeGemState()
    count = seed_demo_catalog(state, f"http://{args.host}:{args.port}", per_family=args.per_family)
    print(f"fake GeM: {count} open tenders on http://{args.host}:{args.port}", flush=True)
    uvicorn.run(create_fake_gem(state), host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
