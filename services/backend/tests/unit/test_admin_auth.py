from __future__ import annotations

from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from support import TEST_CLIENT_ID, admin_token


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
    client: TestClient, token_kwargs: dict[str, Any], status: int, code: str | None
) -> None:
    response = client.get("/v1/admin/me", headers={"Authorization": f"Bearer {admin_token(**token_kwargs)}"})
    assert response.status_code == status, response.text
    if code:
        assert response.json()["error"]["code"] == code
    else:
        assert response.json() == {"username": "owner", "groups": ["admins"]}


def test_missing_or_malformed_auth(client: TestClient) -> None:
    assert client.get("/v1/admin/catalog-runs").status_code == 401
    assert client.get("/v1/admin/catalog-runs", headers={"Authorization": "Basic abc"}).status_code == 401
    assert (
        client.get("/v1/admin/catalog-runs", headers={"Authorization": "Bearer not.a.jwt"}).status_code == 401
    )


def test_every_admin_route_requires_auth(client: TestClient) -> None:
    for method, path in [
        ("GET", "/v1/admin/me"),
        ("GET", "/v1/admin/catalog-runs"),
        ("POST", "/v1/admin/catalog/refresh"),
        ("POST", "/v1/admin/catalog/rebuild"),
        ("GET", "/v1/admin/catalog-runs/x"),
        ("POST", "/v1/admin/catalog-runs/x/cancel"),
        ("POST", "/v1/admin/catalog-runs/x/resume"),
    ]:
        assert client.request(method, path, json={}).status_code == 401, path


def test_client_id_constant_matches_settings() -> None:
    assert TEST_CLIENT_ID == "test-admin-client"
