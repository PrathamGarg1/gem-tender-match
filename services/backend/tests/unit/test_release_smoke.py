"""Check release acceptance with a local HTTP transport. No real credentials or services."""

from __future__ import annotations

from pathlib import Path
from runpy import run_path

import httpx
import pytest

SCRIPT = Path(__file__).resolve().parents[4] / "scripts/deploy/smoke_test.py"
helpers = run_path(str(SCRIPT))
Smoke = helpers["Smoke"]
android_links = helpers["android_links"]
apple_links = helpers["apple_links"]
BUNDLE_ID = helpers["BUNDLE_ID"]


def test_association_files_verify_signing_identity_and_analysis_path() -> None:
    target = {
        "namespace": "android_app",
        "package_name": BUNDLE_ID,
        "sha256_cert_fingerprints": [":".join(["AA"] * 32)],
    }
    statements = [{"relation": ["delegate_permission/common.handle_all_urls"], "target": target}]
    assert android_links(statements)
    target["sha256_cert_fingerprints"] = ["AA:BB"]
    assert not android_links(statements)
    detail = {"appIDs": ["ABCDE12345." + BUNDLE_ID], "components": [{"/": "/analysis/*"}]}
    links = {"applinks": {"details": [detail]}}
    assert apple_links(links)
    detail["appIDs"] = ["ABCDE12345.wrong.application"]
    assert not apple_links(links)
    detail["appIDs"] = ["ABCDE12345." + BUNDLE_ID]
    detail["components"] = [{"/": "/analysis/*", "exclude": True}]
    assert not apple_links(links)


@pytest.mark.parametrize(
    ("status", "where", "ok"),
    [
        (302, "/login", True),
        (302, "/error", False),
        (302, "/login?error=invalid_client", False),
        (302, "https://other.example/login", False),
        (400, "", False),
        (500, "", False),
    ],
)
def test_hosted_login_requires_a_real_redirect(status: int, where: str, ok: bool) -> None:
    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/admin/config.json":
            return httpx.Response(
                200, json={"clientId": "client", "cognitoDomain": "pool.auth.ap-south-1.amazoncognito.com"}
            )
        assert request.url.path == "/oauth2/authorize"
        params = request.url.params
        assert params["client_id"] == "client" and params["code_challenge_method"] == "S256"
        assert len(params["code_challenge"]) == 43 and params["state"]
        assert params["redirect_uri"] == "https://api.example/admin/callback"
        return httpx.Response(status, headers={"location": where})

    smoke = Smoke("https://api.example", False)
    smoke.client.close()
    with httpx.Client(transport=httpx.MockTransport(route)) as client:
        smoke.client = client
        if ok:
            assert "sign-in" in smoke.cognito()
        else:
            with pytest.raises(AssertionError):
                smoke.cognito()


def test_unpublished_catalog_must_fail_in_production() -> None:
    def route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"checks": {"catalog_index": False}})

    smoke = Smoke("https://api.example", False)
    smoke.client.close()
    with httpx.Client(transport=httpx.MockTransport(route)) as client:
        smoke.client = client
        for check in [smoke.ready, smoke.search]:
            with pytest.raises(AssertionError):
                check()


def test_web_android_release_requires_both_signers_and_preserves_full_store_checks() -> None:
    associations = [
        {
            "target": {
                "namespace": "android_app",
                "package_name": name,
                "sha256_cert_fingerprints": [":".join([cert] * 32)],
            },
            "relation": ["delegate_permission/common.handle_all_urls"],
        }
        for name, cert in [(BUNDLE_ID, "AA"), (BUNDLE_ID + ".direct", "BB")]
    ]

    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("assetlinks.json"):
            return httpx.Response(200, json=associations)
        return httpx.Response(200, json={})

    smoke = Smoke("https://api.example", False, web_and_android=True)
    smoke.client.close()
    with httpx.Client(transport=httpx.MockTransport(route)) as client:
        smoke.client = client
        assert "Apple release deferred" in smoke.public_pages()
        smoke.web_and_android = False
        with pytest.raises(AssertionError, match="iOS team ID"):
            smoke.public_pages()
        smoke.web_and_android = True
        associations.pop()
        with pytest.raises(AssertionError, match="Direct signing"):
            smoke.public_pages()


def test_download_probe_requests_four_bytes_and_rejects_html() -> None:
    visited = []
    content_type = "application/vnd.android.package-archive"

    def route(request: httpx.Request) -> httpx.Response:
        name = request.url.path.split("/")[-1]
        visited.append(name)
        if request.method == "HEAD":
            return httpx.Response(
                200,
                headers={"Content-Length": "999", "Content-Type": content_type, "Content-Disposition": name},
            )
        assert request.headers["range"] == "bytes=0-3"
        return httpx.Response(206, headers={"Content-Range": "bytes 0-3/999"}, content=b"PK\x03\x04")

    smoke = Smoke("https://api.example", False, web_and_android=True)
    smoke.client.close()
    with httpx.Client(transport=httpx.MockTransport(route)) as client:
        smoke.client = client
        assert "Direct" in smoke.downloads()
        assert visited == ["onbusiness-tenders.apk"] * 2 + ["onbusiness-tenders-direct.apk"] * 2
        content_type = "text/html"
        with pytest.raises(AssertionError, match="wrong APK type"):
            smoke.downloads()
