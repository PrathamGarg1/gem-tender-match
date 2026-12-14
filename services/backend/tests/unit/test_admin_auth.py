from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from support import TEST_CLIENT_ID, admin_settings, admin_token

from app.config.secrets import load_secrets


@pytest.fixture
def protected_client(app_factory: Any, tmp_path: Path) -> Iterator[TestClient]:
    settings = admin_settings(tmp_path, app_env="development", cognito_domain="login.example.test")
    with TestClient(app_factory(settings=settings, secrets=load_secrets(admin_settings(tmp_path)))) as c:
        yield c


@pytest.mark.parametrize(
    ("token_kwargs", "status", "code"),
    [
        ({}, 200, None),
        ({"groups": []}, 403, "forbidden"),
        ({"groups": ["viewers"]}, 403, "forbidden"),
        ({"token_use": "id"}, 401, "invalid_token"),
        ({"client_id": "another-client"}, 401, "invalid_token"),
        ({"issuer": "https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_Other"}, 401, "invalid_token"),
        ({"expires_in": -120}, 401, "invalid_token"),
        ({"key": rsa.generate_private_key(public_exponent=65537, key_size=2048)}, 401, "invalid_token"),
    ],
)
def test_admin_token_rules(
    protected_client: TestClient, token_kwargs: dict[str, Any], status: int, code: str | None
) -> None:
    response = protected_client.get(
        "/v1/admin/me", headers={"Authorization": f"Bearer {admin_token(**token_kwargs)}"}
    )
    assert response.status_code == status, response.text
    if code:
        assert response.json()["error"]["code"] == code
    else:
        assert response.json() == {"username": "owner", "groups": ["admins"]}


def test_missing_or_malformed_auth(protected_client: TestClient) -> None:
    assert protected_client.get("/v1/admin/catalog-runs").status_code == 401
    assert (
        protected_client.get("/v1/admin/catalog-runs", headers={"Authorization": "Basic abc"}).status_code
        == 401
    )
    assert (
        protected_client.get(
            "/v1/admin/catalog-runs", headers={"Authorization": "Bearer not.a.jwt"}
        ).status_code
        == 401
    )


def test_every_admin_route_requires_auth(protected_client: TestClient) -> None:
    for method, path in [
        ("GET", "/v1/admin/me"),
        ("GET", "/v1/admin/catalog-runs"),
        ("POST", "/v1/admin/catalog/refresh"),
        ("POST", "/v1/admin/catalog/rebuild"),
        ("GET", "/v1/admin/catalog-runs/x"),
        ("POST", "/v1/admin/catalog-runs/x/cancel"),
        ("POST", "/v1/admin/catalog-runs/x/resume"),
    ]:
        assert protected_client.request(method, path, json={}).status_code == 401, path


def test_client_id_constant_matches_settings() -> None:
    assert TEST_CLIENT_ID == "test-admin-client"


def test_admin_me_needs_no_token(client: TestClient) -> None:
    response = client.get("/v1/admin/me")
    assert response.status_code == 200, response.text
    assert response.json() == {"username": "owner", "groups": ["admins"]}


def test_a_stray_token_is_ignored(client: TestClient) -> None:
    response = client.get("/v1/admin/me", headers={"Authorization": "Bearer not-a-token"})
    assert response.status_code == 200
    assert response.json()["username"] == "owner"


def test_catalog_routes_are_open(client: TestClient) -> None:
    assert client.get("/v1/admin/catalog-runs").status_code == 200
    missing = client.get("/v1/admin/catalog-runs/does-not-exist")
    assert missing.status_code == 404
    refresh = client.post("/v1/admin/catalog/refresh")
    assert refresh.status_code == 422
    assert refresh.json()["error"]["code"] == "idempotency_key_required"
