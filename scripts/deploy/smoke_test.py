#!/usr/bin/env python3
"""Post-deploy smoke test against a running environment. Read-only apart from one search.

    cd services/backend
    uv run python ../../scripts/deploy/smoke_test.py https://api.mobile.onbusiness.in
    uv run python ../../scripts/deploy/smoke_test.py https://api.mobile.onbusiness.in --web-and-android
    uv run python ../../scripts/deploy/smoke_test.py http://127.0.0.1:8000 --local

Checks: HTTP to HTTPS redirect, TLS, live and ready health, one catalog search, the public
pages and app-link files, the admin dashboard headers and configuration, the Cognito issuer
and that admin endpoints reject anonymous calls. Bedrock is checked separately by
bedrock_smoke.py. Prints status codes and counts only, never request or response bodies.
Exit code 0 only when every required check passes.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import re
import secrets
import sys
import uuid
from collections.abc import Callable
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

SEARCH_QUERY = "solar street light"
BUNDLE_ID = "in.onbusiness.gemtendermatch"
FINGERPRINT = re.compile(r"(?:[0-9A-F]{2}:){31}[0-9A-F]{2}", re.IGNORECASE)


def android_links(data: list[dict], package: str = BUNDLE_ID) -> bool:
    for statement in data:
        target = statement.get("target", {})
        fingerprints = target.get("sha256_cert_fingerprints", [])
        if (
            "delegate_permission/common.handle_all_urls" in statement.get("relation", [])
            and target.get("namespace") == "android_app"
            and target.get("package_name") == package
            and fingerprints
            and all(FINGERPRINT.fullmatch(value) for value in fingerprints)
        ):
            return True
    return False


def apple_links(data: dict) -> bool:
    for detail in data.get("applinks", {}).get("details", []):
        ids = detail.get("appIDs", [])
        if any(re.fullmatch(r"[0-9A-Z]{10}\." + re.escape(BUNDLE_ID), name) for name in ids) and any(
            item.get("/") == "/analysis/*" and not item.get("exclude")
            for item in detail.get("components", [])
        ):
            return True
    return False


class Smoke:
    def __init__(self, base: str, local: bool, *, web_and_android: bool = False) -> None:
        self.base = base.rstrip("/")
        self.local = local
        self.web_and_android = web_and_android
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
        target = urlsplit(r.headers.get("location", ""))
        expect(
            target.scheme == "https"
            and target.hostname == urlsplit(self.base).hostname
            and target.port in (None, 443)
            and target.path == "/v1/health/live",
            "unexpected HTTPS redirect",
        )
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
        if self.local and failing == ["catalog_index"]:
            raise Warning("no catalog index yet; run the first catalog refresh from the admin dashboard")
        raise AssertionError(f"status {r.status_code}, failing checks {failing}")

    def search(self) -> str:
        r = self.client.post(
            self.base + "/v1/search",
            json={"query": SEARCH_QUERY, "limit": 5, "start_analysis": False},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )
        if self.local and r.status_code == 503:
            raise Warning("search unavailable (503); expected before the first catalog refresh")
        expect(r.status_code == 200, f"status {r.status_code}")
        body = r.json()
        expect(body.get("analysis_job") is None, "browse-only search started a job")
        expect(self.local or bool(body.get("candidates")), "no candidates in the deployed catalog")
        return (
            f"{len(body['candidates'])} candidates, catalog {body['catalog_version']}, "
            f"server search time {body['took_ms']} ms"
        )

    def public_pages(self) -> str:
        missing = []
        for path in ("/privacy", "/.well-known/assetlinks.json", "/.well-known/apple-app-site-association"):
            r = self.get(path)
            expect(r.status_code == 200, f"{path} returned {r.status_code}")
            if path.endswith("assetlinks.json") and not android_links(r.json()):
                missing.append("Android signing fingerprint")
            if (
                path.endswith("assetlinks.json")
                and self.web_and_android
                and not android_links(r.json(), BUNDLE_ID + ".direct")
            ):
                missing.append("Direct signing fingerprint")
            if path.endswith("association") and not self.web_and_android and not apple_links(r.json()):
                missing.append("iOS team ID")
        if missing and not self.local:
            raise AssertionError("app links missing " + " and ".join(missing))
        if self.web_and_android:
            return "privacy, original Android and Direct associations verified. Apple release deferred"
        return (
            "privacy served, app identities optional locally"
            if self.local
            else "privacy and app links verified"
        )

    def seller(self) -> str:
        for path in ("/", "/settings", "/results", "/preferences"):
            page = self.get(path)
            expect(
                page.status_code == 200 and "/_expo/static/" in page.text, f"seller shell missing at {path}"
            )
            expect(
                "script-src 'self'" in page.headers.get("Content-Security-Policy", ""), "missing seller CSP"
            )
            expect("no-store" in page.headers.get("Cache-Control", ""), "stale seller shell could be cached")
        return "web entry and shared routes served"

    def downloads(self) -> str:
        for suffix in ("", "-direct"):
            filename = f"onbusiness-tenders{suffix}.apk"
            url = self.base + "/downloads/" + filename
            head = self.client.head(url)
            expect(head.status_code == 200, f"{filename} returned {head.status_code}")
            expect(
                head.headers.get("Content-Type") == "application/vnd.android.package-archive",
                "wrong APK type",
            )
            size = int(head.headers.get("Content-Length", "0"))
            expect(
                size > 0 and filename in head.headers.get("Content-Disposition", ""), "invalid APK metadata"
            )
            with self.client.stream("GET", url, headers={"Range": "bytes=0-3"}) as start:
                expect(start.status_code == 206, f"resuming {filename} failed")
                expect(start.headers.get("Content-Range") == f"bytes 0-3/{size}", "wrong APK size")
                expect(
                    start.headers.get("Content-Length") == "4" and start.read() == b"PK\x03\x04",
                    "invalid APK header",
                )
        return "original and Direct download headers and byte ranges verified"

    def admin(self) -> str:
        r = self.get("/admin/")
        expect(r.status_code == 200, f"/admin/ returned {r.status_code}")
        csp = r.headers.get("content-security-policy", "")
        expect("default-src 'none'" in csp and "frame-ancestors 'none'" in csp, "missing strict CSP")
        if not self.local:
            expect("max-age=" in r.headers.get("strict-transport-security", ""), "missing HSTS")
        config = self.get("/admin/config.json").json()
        expect(config.get("authRequired") is (not self.local), "wrong admin authentication mode")
        if self.local:
            expect(self.get("/v1/admin/me").status_code == 200, "local dashboard unavailable")
            return "local dashboard and headers"
        expect(bool(config.get("clientId")) and bool(config.get("cognitoDomain")), "admin config incomplete")
        if self.web_and_android:
            expect(config.get("publicOverview") is True, "login-free catalog overview is disabled")
            overview = self.get("/admin/overview.json")
            expect(overview.status_code == 200, "public overview unavailable")
            data = overview.json()
            expect(
                data.get("runs") == [] and data["status"].get("current_run") is None,
                "private history exposed",
            )
            feed = self.get("/v1/tenders?limit=1").raise_for_status().json()
            expect(feed["catalog_version"] == data["status"]["catalog_version"], "catalog versions disagree")
        return "headers and configuration"

    def admin_auth(self) -> str:
        anonymous = self.get("/v1/admin/me")
        expect(anonymous.status_code == 401, f"/v1/admin/me without a token returned {anonymous.status_code}")
        return "anonymous access rejected"

    def cognito(self) -> str:
        config = self.get("/admin/config.json").json()
        domain = config.get("cognitoDomain", "")
        expect(
            bool(re.fullmatch(r"[a-z0-9-]+\.auth\.[a-z0-9-]+\.amazoncognito\.com", domain)),
            "invalid or empty Cognito hosted domain",
        )
        expect(bool(config.get("clientId")), "missing Cognito client ID")
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        params = {
            "response_type": "code",
            "client_id": config["clientId"],
            "redirect_uri": self.base + "/admin/callback",
            "scope": "openid email",
            "state": secrets.token_urlsafe(24),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        url = f"https://{domain}/oauth2/authorize"
        r = self.client.get(url, params=params)
        # Never follow a callback or submit credentials. A hosted /error redirect is a failure.
        target = urlsplit(urljoin(url, r.headers.get("location", "")))
        expect(
            r.status_code in (302, 303, 307)
            and target.scheme == "https"
            and target.netloc == domain
            and target.path.rstrip("/") in ("/login", "/login/continue")
            and not {"error", "error_description"}.intersection(parse_qs(target.query)),
            f"expected a hosted login redirect, got {r.status_code} or an error destination",
        )
        return "hosted sign-in accepts the public client and callback"

    def run(self) -> int:
        if not self.local:
            self.check("HTTP redirects to HTTPS", self.redirect)
        self.check("live", self.live)
        self.check("ready", self.ready)
        self.check("search", self.search)
        self.check("public pages", self.public_pages)
        if self.web_and_android:
            self.check("seller web app", self.seller)
            self.check("Android downloads", self.downloads)
        self.check("admin dashboard", self.admin)
        if not self.local:
            self.check("admin authentication", self.admin_auth)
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
        "--web-and-android",
        action="store_true",
        help="require seller web, public overview and both Android downloads. Defer Apple identity validation.",
    )
    parser.add_argument(
        "--local", action="store_true", help="plain HTTP local server: skip TLS, HSTS and Cognito"
    )
    args = parser.parse_args()
    if not args.local and not args.base_url.startswith("https://"):
        parser.error("use an https:// URL, or --local for a local server")
    if args.local and args.web_and_android:
        parser.error("the Web and Android release checks require the HTTPS deployment")
    smoke = Smoke(args.base_url, args.local, web_and_android=args.web_and_android)
    try:
        return smoke.run()
    finally:
        smoke.client.close()


if __name__ == "__main__":
    sys.exit(main())
