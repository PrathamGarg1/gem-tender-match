#!/usr/bin/env python3
"""Post-deploy smoke test against a running environment. Read-only apart from one search.

    cd services/backend
    uv run python ../../scripts/deploy/smoke_test.py https://api.mobile.onbusiness.in
    uv run python ../../scripts/deploy/smoke_test.py http://127.0.0.1:8000 --local

Checks: HTTP to HTTPS redirect, TLS, live and ready health, one catalog search, the public
pages and app-link files, the admin dashboard headers and configuration, the Cognito issuer
and that admin endpoints reject anonymous calls. Bedrock is checked separately by
bedrock_smoke.py. Prints status codes and counts only, never request or response bodies.
Exit code 0 only when every required check passes.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx

SEARCH_QUERY = "solar street light"


class Smoke:
    def __init__(self, base: str, local: bool) -> None:
        self.base = base.rstrip("/")
        self.local = local
        self.client = httpx.Client(timeout=20.0, follow_redirects=False)
        self.failures = 0
        self.warnings = 0

    def check(self, name: str, fn: Callable[[], str]) -> None:
        try:
            detail = fn()
        except Warning as warn:
            self.warnings += 1
            print(f"WARN  {name}: {warn}")
        except Exception as exc:
            self.failures += 1
            print(f"FAIL  {name}: {type(exc).__name__}: {exc}")
        else:
            print(f"PASS  {name}{': ' + detail if detail else ''}")

    def get(self, path: str, **kwargs: object) -> httpx.Response:
        return self.client.get(self.base + path, **kwargs)  # type: ignore[arg-type]

    def redirect(self) -> str:
        host = urlsplit(self.base).netloc
        r = self.client.get(f"http://{host}/v1/health/live")
        expect(r.status_code in (301, 302, 307, 308), f"HTTP returned {r.status_code}")
        expect(r.headers.get("location", "").startswith(f"https://{host}"), "redirect target is not HTTPS")
        return str(r.status_code)

    def live(self) -> str:
        r = self.get("/v1/health/live")
        expect(r.status_code == 200 and r.json().get("status") == "ok", f"status {r.status_code}")
        return "ok"

    def ready(self) -> str:
        r = self.get("/v1/health/ready")
        checks = r.json().get("checks", {})
        if r.status_code == 200:
            return "ready"
        failing = sorted(k for k, v in checks.items() if not v)
        if failing == ["catalog_index"]:
            raise Warning("no catalog index yet; run the first catalog refresh from the admin dashboard")
        raise AssertionError(f"status {r.status_code}, failing checks {failing}")

    def search(self) -> str:
        r = self.client.post(
            self.base + "/v1/search",
            json={"query": SEARCH_QUERY, "limit": 5},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )
        if r.status_code == 503:
            raise Warning("search unavailable (503); expected before the first catalog refresh")
        expect(r.status_code == 200, f"status {r.status_code}")
        body = r.json()
        return (
            f"{len(body['candidates'])} candidates, catalog {body['catalog_version']}, "
            f"server search time {body['took_ms']} ms"
        )

    def public_pages(self) -> str:
        for path in ("/privacy", "/.well-known/assetlinks.json", "/.well-known/apple-app-site-association"):
            r = self.get(path)
            expect(r.status_code == 200, f"{path} returned {r.status_code}")
        return "privacy and app-link files served"

    def admin(self) -> str:
        r = self.get("/admin/")
        expect(r.status_code == 200, f"/admin/ returned {r.status_code}")
        csp = r.headers.get("content-security-policy", "")
        expect("default-src 'none'" in csp and "frame-ancestors 'none'" in csp, "missing strict CSP")
        if not self.local:
            expect("max-age=" in r.headers.get("strict-transport-security", ""), "missing HSTS")
        config = self.get("/admin/config.json").json()
        expect(bool(config.get("clientId")) and bool(config.get("cognitoDomain")), "admin config incomplete")
        anonymous = self.get("/v1/admin/me")
        expect(anonymous.status_code == 401, f"/v1/admin/me without a token returned {anonymous.status_code}")
        return "headers, configuration and anonymous rejection"

    def cognito(self) -> str:
        config = self.get("/admin/config.json").json()
        domain = config["cognitoDomain"]
        r = self.client.get(f"https://{domain}/oauth2/authorize", params={"response_type": "code"})
        expect(r.status_code < 500, f"hosted sign-in returned {r.status_code}")
        return f"hosted domain {domain} responds"

    def run(self) -> int:
        if not self.local:
            self.check("HTTP redirects to HTTPS", self.redirect)
        self.check("live", self.live)
        self.check("ready", self.ready)
        self.check("search", self.search)
        self.check("public pages", self.public_pages)
        self.check("admin dashboard", self.admin)
        if not self.local:
            self.check("Cognito hosted sign-in", self.cognito)
        print(f"\n{self.failures} failed, {self.warnings} warnings")
        return 1 if self.failures else 0


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("base_url")
    parser.add_argument(
        "--local", action="store_true", help="plain HTTP local server: skip TLS, HSTS and Cognito"
    )
    args = parser.parse_args()
    if not args.local and not args.base_url.startswith("https://"):
        parser.error("use an https:// URL, or --local for a local server")
    return Smoke(args.base_url, args.local).run()


if __name__ == "__main__":
    sys.exit(main())
