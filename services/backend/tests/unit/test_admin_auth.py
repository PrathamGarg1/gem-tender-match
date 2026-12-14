"""The owner dashboard is open. Catalog routes do not ask for a sign-in token."""

from __future__ import annotations

from fastapi.testclient import TestClient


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
