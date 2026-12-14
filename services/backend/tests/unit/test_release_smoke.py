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
