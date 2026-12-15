#!/usr/bin/env python3
"""Attach the Expo web export to a local API for browser QA. Never packaged for AWS."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services/backend"))

import uvicorn  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from starlette.staticfiles import StaticFiles  # noqa: E402

from app.config.settings import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402


def main() -> None:
    settings = get_settings()
    if not settings.is_local or not settings.gem_allow_insecure_test_hosts:
        raise RuntimeError("Only run this preview with the local GeM fixture server.")
    if os.environ.get("PLAYWRIGHT_FIXTURES") == "1":
        if settings.ai_provider != "disabled" or os.environ.get("API_HOST") != "127.0.0.1":
            raise RuntimeError("Browser tests require an isolated, offline local server.")
        sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "services/backend/tests")]
        from fakes.tenders import ranking_reply, routing_model_reply
        from support import ScriptedModel

        app = create_app(settings, model=ScriptedModel(routing_model_reply(ranking_reply(strong=5))))
    else:
        app = create_app(settings)
    dist = ROOT / "apps/mobile/dist"
    if not (dist / "index.html").is_file():
        raise RuntimeError("Build the Expo web export first.")

    def index() -> FileResponse:
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-store"})

    # NetInfo checks reachability with HEAD / on the web. Serve the same
    # headers as GET so a working preview never reports a false outage.
    for path in ("/", "/results", "/preferences", "/settings", "/tender/{bid:path}"):
        app.add_api_route(path, index, methods=["GET", "HEAD"], include_in_schema=False)
    app.mount("/", StaticFiles(directory=dist))
    # Browser preview URLs may contain the local test query.
    uvicorn.run(app, host=os.environ["API_HOST"], port=int(os.environ["API_PORT"]), access_log=False)


if __name__ == "__main__":
    main()
