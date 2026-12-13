#!/usr/bin/env python3
"""Export the backend OpenAPI document for the generated TypeScript client.

Run from services/backend with `uv run python ../../scripts/local/export_openapi.py`.
With --check, exit non-zero when the committed document differs.
"""

from __future__ import annotations

import json
import secrets
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "backend"))
TARGET = ROOT / "packages" / "api-client" / "openapi.json"


def build() -> str:
    from app.config.settings import Settings
    from app.main import create_app

    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="test",
            database_path=Path(tmp) / "openapi.db",
            object_store="local",
            local_object_store_dir=Path(tmp) / "objects",
            job_token_hmac_secret=secrets.token_hex(32),
            request_hmac_secret=secrets.token_hex(32),
            ai_provider="disabled",
            push_provider="disabled",
            log_level="WARNING",
        )
        app = create_app(settings, run_worker=False, embedder=None)
        schema = app.openapi()
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def main() -> int:
    document = build()
    if "--check" in sys.argv:
        current = TARGET.read_text() if TARGET.exists() else ""
        if current != document:
            print("packages/api-client/openapi.json is out of date; run make openapi", file=sys.stderr)
            return 1
        print("openapi.json is up to date")
        return 0
    TARGET.write_text(document)
    print(f"wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
