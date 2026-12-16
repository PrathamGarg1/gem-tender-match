"""Serves the compiled admin dashboard under /admin/ with strict security headers.

Only public SPA settings are served here. Deployed admin API routes require an admin access token.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from app.api.deps import get_container
from app.api.errors import ApiException
from app.config.settings import Settings
from app.container import Container

_CONTENT_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


def admin_headers(settings: Settings) -> dict[str, str]:
    connect = "'self'"
    if not settings.is_local and settings.cognito_domain:
        connect += f" https://{settings.cognito_domain}"
    headers = {
        "Content-Security-Policy": (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            f"font-src 'self'; connect-src {connect}; base-uri 'none'; form-action 'none'; "
            "frame-ancestors 'none'"
        ),
        "Cross-Origin-Opener-Policy": "same-origin",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
        "X-Robots-Tag": "noindex, nofollow",
    }
    if not settings.is_local:
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return headers


def build_router(static_dir: Path | None) -> APIRouter:
    router = APIRouter(include_in_schema=False)

    @router.get("/admin/config.json")
    def admin_config(container: Container = Depends(get_container)) -> JSONResponse:
        s = container.settings
        return JSONResponse(
            {
                "authRequired": not s.is_local,
                **({"publicOverview": True} if s.admin_public_overview and not s.is_local else {}),
                "cognitoDomain": s.cognito_domain or "",
                "clientId": s.cognito_app_client_id or "",
            },
            headers={**admin_headers(s), "Cache-Control": "no-store"},
        )

    @router.get("/admin/overview.json")
    def overview(container: Container = Depends(get_container)) -> JSONResponse:
        settings = container.settings
        if not settings.admin_public_overview:
            raise ApiException(404, "not_found", "Not found.")
        if container.catalog is None:
            raise ApiException(503, "catalog_unavailable", "Catalog unavailable.")
        status = container.catalog.status()
        # Public counts and publication times only. Run history and all commands require an admin.
        summary = status.model_dump(
            mode="json",
            include={
                "catalog_version",
                "last_successful_refresh_at",
                "last_incremental_at",
                "open_tenders",
                "index_version",
                "stale",
                "daily_refresh_hour_ist",
            },
        )
        return JSONResponse(
            {"status": {**summary, "current_run": None}, "runs": []},
            headers={**admin_headers(settings), "Cache-Control": "no-store"},
        )

    if static_dir is None:
        return router
    root = static_dir.resolve()
    index = root / "index.html"

    @router.get("/admin")
    def admin_redirect() -> RedirectResponse:
        return RedirectResponse("/admin/", status_code=308)

    def page(container: Container) -> FileResponse:
        if not index.is_file():
            raise ApiException(404, "not_found", "Admin dashboard is not installed.")
        return FileResponse(
            index,
            media_type="text/html; charset=utf-8",
            headers={**admin_headers(container.settings), "Cache-Control": "no-store"},
        )

    @router.get("/admin/")
    def admin_index(container: Container = Depends(get_container)) -> FileResponse:
        return page(container)

    @router.get("/admin/callback")
    def admin_callback(container: Container = Depends(get_container)) -> FileResponse:
        return page(container)

    @router.get("/admin/assets/{name}")
    def admin_asset(name: str, container: Container = Depends(get_container)) -> FileResponse:
        path = (root / "assets" / name).resolve()
        content_type = _CONTENT_TYPES.get(path.suffix)
        if path.parent != root / "assets" or content_type is None or not path.is_file():
            raise ApiException(404, "not_found", "Not found.")
        return FileResponse(
            path,
            media_type=content_type,
            headers={
                **admin_headers(container.settings),
                "Cache-Control": "public, max-age=31536000, immutable",
            },
        )

    return router
