"""Publish the seller web export on the API origin without shadowing other routes."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from starlette.staticfiles import StaticFiles

_PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
        "base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'"
    ),
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Referrer-Policy": "no-referrer",
}


def install_seller(app: FastAPI, directory: Path | None) -> None:
    if directory is None:
        return
    root = directory.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError("Seller web export is missing index.html")

    def shell() -> FileResponse:
        return FileResponse(index, media_type="text/html", headers=_PAGE_HEADERS)

    for route in ("/", "/results", "/preferences", "/settings", "/tender/{bid:path}"):
        app.add_api_route(route, shell, methods=["GET", "HEAD"], include_in_schema=False)

    @app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
    def favicon() -> FileResponse:
        return FileResponse(root / "favicon.ico", media_type="image/x-icon")

    for name in ("_expo", "assets"):
        app.mount("/" + name, StaticFiles(directory=root / name), name="seller-" + name)
