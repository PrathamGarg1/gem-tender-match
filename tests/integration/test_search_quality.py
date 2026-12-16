"""Hybrid search with the real pinned bge-small-en-v1.5 model, and reads during index swaps."""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any

import pytest
from fakes.fake_gem import FakeGemState, make_doc
from fastapi.testclient import TestClient
from support import MODEL_DIR, admin_token, real_model_available

AUTH = {"Authorization": f"Bearer {admin_token()}"}

CATALOG = [
    ("Supply and installation of Reverse Osmosis water treatment unit", "Water Treatment Plant"),
    ("RO Plant 1000 LPH with UV", "Water Purification System"),
    ("Hydrochloric Acid AR grade", "Laboratory Chemicals"),
    ("Sulphuric acid 98 percent", "Industrial Chemicals"),
    ("Macro pipette set", "Laboratory Equipment"),
    ("Online UPS 5 KVA with battery", "UPS"),
    ("Split AC 2 Ton 5 star", "Air Conditioner"),
    ("Office chairs revolving", "Furniture"),
    ("Desktop computer i5", "Computers"),
    ("Annual maintenance of DG set", "Repair and Maintenance Services"),
]


def refresh(client: TestClient) -> None:
    response = client.post(
        "/v1/admin/catalog/refresh", headers={**AUTH, "Idempotency-Key": str(uuid.uuid4())}
    )
    run_id = response.json()["run_id"]
    deadline = time.monotonic() + 60
    while True:
        run = client.get(f"/v1/admin/catalog-runs/{run_id}", headers=AUTH).json()
        if run["status"] not in ("running", "cancelling"):
            assert run["status"] == "succeeded", run
            return
        assert time.monotonic() < deadline
        time.sleep(0.05)


def test_bid_search_returns_only_the_exact_open_listing(app_factory: Any, gem_state: FakeGemState) -> None:
    reverse = make_doc(3, "Reverse auction", "Services")
    reverse["b_bid_number"] = "GEM/2026/R/123456"
    gem_state.docs.extend(
        [
            make_doc(1, "Water plant", "Machinery"),
            make_doc(2, "Water plant", "Machinery", end_at="2020-02-01T09:30:00Z"),
            reverse,
        ]
    )
    with TestClient(app_factory()) as client:
        refresh(client)

        def search(query: str) -> list[dict[str, Any]]:
            result = client.post("/v1/search", json={"query": query}).json()
            assert result["analysis_job"] is None
            return list(result["candidates"])

        for query in ["GEM/2026/B/7000001", "gem / 2026 / b / 7000001", r"GEM\/2026\/B\/7000001"]:
            hits = search(query)
            assert [hit["bid_number"] for hit in hits] == ["GEM/2026/B/7000001"]
            assert hits[0]["hybrid_score"] == 1.0
        assert [hit["bid_number"] for hit in search("gem/2026/r/123456")] == ["GEM/2026/R/123456"]
        assert not search("GEM/2026/B/7000002")
        assert not search("GEM/2026/B/9999999")
        assert not search("GEM/2026/R/7000001")


@pytest.mark.model
@pytest.mark.skipif(not real_model_available(), reason="pinned embedding model not fetched")
def test_real_model_acronym_and_semantic_search(app_factory: Any, gem_state: FakeGemState) -> None:
    from app.search.embedder import FastEmbedEmbedder

    embedder = FastEmbedEmbedder(MODEL_DIR, "BAAI/bge-small-en-v1.5", workers=1)
    for i, (title, category) in enumerate(CATALOG):
        gem_state.docs.append(make_doc(i, title, category))
    with TestClient(app_factory(embedder=embedder)) as client:
        refresh(client)
        response = client.post("/v1/search", json={"query": "RO plant", "limit": 50}).json()
        titles = [c["title"] for c in response["candidates"]]
        assert titles[0] == "RO Plant 1000 LPH with UV"
        # Semantic connection RO -> reverse osmosis, ahead of acids and pipettes.
        assert titles.index("Supply and installation of Reverse Osmosis water treatment unit") < titles.index(
            "Hydrochloric Acid AR grade"
        )
        assert titles.index("Supply and installation of Reverse Osmosis water treatment unit") < titles.index(
            "Macro pipette set"
        )
        assert response["took_ms"] < 50

        ups = [c["title"] for c in client.post("/v1/search", json={"query": "UPS"}).json()["candidates"]]
        assert ups[0] == "Online UPS 5 KVA with battery"
        ac = [c["title"] for c in client.post("/v1/search", json={"query": "AC"}).json()["candidates"]]
        assert ac[0] == "Split AC 2 Ton 5 star"


def test_concurrent_reads_while_index_swaps(app_factory: Any, gem_state: FakeGemState) -> None:
    for i in range(60):
        gem_state.docs.append(make_doc(i, f"Water pump {i}", "Pumps"))
    with TestClient(app_factory()) as client:
        refresh(client)
        errors: list[str] = []
        counts: set[int] = set()
        stop = threading.Event()

        def reader() -> None:
            while not stop.is_set():
                response = client.post("/v1/search", json={"query": "water pump", "limit": 50})
                if response.status_code != 200:
                    errors.append(str(response.status_code))
                    continue
                body = response.json()
                counts.add(body["catalog_version"])
                if not body["candidates"]:
                    errors.append("empty during swap")

        threads = [threading.Thread(target=reader) for _ in range(3)]
        for t in threads:
            t.start()
        for i in range(60, 90):
            gem_state.docs.append(make_doc(i, f"Water pump {i}", "Pumps"))
        refresh(client)
        refresh(client)
        stop.set()
        for t in threads:
            t.join()
        assert not errors
        assert counts <= {1, 2, 3}
        assert client.get("/v1/tenders").json()["catalog_version"] == 3
