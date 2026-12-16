"""Gate 0: empty health and search contract tests."""

from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient


def test_live(client: TestClient) -> None:
    response = client.get("/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_reports_missing_index_without_details(client: TestClient) -> None:
    response = client.get("/v1/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["migrations"] is True
    assert body["checks"]["catalog_index"] is False


def test_empty_feed_contract(client: TestClient) -> None:
    response = client.get("/v1/tenders", params={"limit": 50, "sort": "closing_soon"})
    assert response.status_code == 200
    body = response.json()
    counts = body.pop("product_counts")
    assert len(counts) == 32 and set(counts.values()) == {0}
    assert body == {
        "items": [],
        "next_cursor": None,
        "catalog_version": 0,
        "last_refreshed_at": None,
    }


def test_feed_limit_maximum_is_50(client: TestClient) -> None:
    assert client.get("/v1/tenders", params={"limit": 51}).status_code == 422


def test_empty_search_contract(client: TestClient) -> None:
    response = client.post("/v1/search", json={"query": "RO plant", "limit": 50})
    assert response.status_code == 200
    body = response.json()
    assert body["candidates"] == []
    assert body["analysis_job"] is None
    assert body["catalog_version"] == 0
    assert isinstance(body["took_ms"], int)


def test_search_validation(client: TestClient) -> None:
    assert client.post("/v1/search", json={"query": "x"}).status_code == 422
    assert client.post("/v1/search", json={"query": "x" * 201}).status_code == 422
    assert client.post("/v1/search", json={"query": "RO plant", "limit": 0}).status_code == 422
    assert client.post("/v1/search", json={"query": "RO plant", "limit": 51}).status_code == 422
    bad = client.post("/v1/search", json={"query": "RO plant", "extra": 1})
    assert bad.status_code == 422
    # Validation errors name fields but never echo submitted values.
    assert "RO plant" not in bad.text
    assert bad.json()["error"]["code"] == "invalid_request"


def test_error_envelope_shape(client: TestClient) -> None:
    response = client.get("/v1/tenders/GEM%2F2026%2FB%2F1")
    assert response.status_code == 404
    assert set(response.json()["error"]) == {"code", "message", "retryable", "retry_after_seconds"}


def test_schema_has_no_user_or_history_tables(client: TestClient, settings) -> None:  # type: ignore[no-untyped-def]
    conn = sqlite3.connect(settings.database_path)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for forbidden in ("users", "seller_profiles", "saved_searches", "search_history"):
        assert forbidden not in names
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_openapi_contains_core_contracts(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    names = set(schema["components"]["schemas"])
    for model in (
        "TenderSummary",
        "SearchRequest",
        "SearchResponse",
        "SellerPreferences",
        "AnalysisJob",
        "AnalysisCandidate",
        "TenderReadStatus",
        "RankingResponse",
        "TenderDetail",
        "TenderItem",
        "DeliveryPlace",
        "LabelledRequirement",
        "SpecialRequirement",
        "EvidenceReference",
        "TenderAttachment",
        "CatalogRun",
        "APIError",
    ):
        assert model in names, model


def test_security_headers(client: TestClient) -> None:
    response = client.get("/v1/health/live")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"
