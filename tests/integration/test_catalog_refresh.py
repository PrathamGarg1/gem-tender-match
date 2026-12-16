"""Gate 1: manual catalog refresh against the fake GeM server."""

from __future__ import annotations

import time
import uuid
from typing import Any

from fakes.fake_gem import FakeGemState, make_doc
from fastapi.testclient import TestClient
from support import admin_token

AUTH = {"Authorization": f"Bearer {admin_token()}"}


def start(client: TestClient, mode: str = "refresh", key: str | None = None) -> dict[str, Any]:
    headers = {**AUTH, "Idempotency-Key": key or str(uuid.uuid4())}
    if mode == "rebuild":
        response = client.post("/v1/admin/catalog/rebuild", headers=headers, json={"confirmation": "REBUILD"})
    else:
        response = client.post("/v1/admin/catalog/refresh", headers=headers)
    assert response.status_code in (200, 202), response.text
    return response.json()


def wait(client: TestClient, run_id: str, timeout: float = 20.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = client.get(f"/v1/admin/catalog-runs/{run_id}", headers=AUTH).json()
        if run["status"] not in ("running", "cancelling"):
            return run
        time.sleep(0.02)
    raise AssertionError("catalog run did not finish")


def seed(state: FakeGemState, n: int = 25) -> None:
    titles = [
        ("Reverse Osmosis Plant 500 LPH", "Water Purification Plant"),
        ("Hydrochloric Acid 35 percent", "Laboratory Chemicals"),
        ("Online UPS 10 KVA", "Uninterruptible Power Supply"),
        ("Split Air Conditioner 1.5 Ton", "Air Conditioner"),
        ("RO water purifier with installation", "Water Purifier"),
    ]
    for i in range(n):
        title, category = titles[i % len(titles)]
        state.docs.append(
            make_doc(
                i,
                f"{title} lot {i}",
                category,
                end_at=f"2030-01-{1 + i % 28:02d}T09:30:00Z",
                as_arrays=i % 2 == 0,
            )
        )


def search(client: TestClient, query: str) -> list[dict[str, Any]]:
    response = client.post("/v1/search", json={"query": query, "limit": 50})
    assert response.status_code == 200
    return response.json()["candidates"]


def test_refresh_walks_all_pages_and_serves_search(client: TestClient, gem_state: FakeGemState) -> None:
    seed(gem_state, 25)
    run = wait(client, start(client)["run_id"])
    assert run["status"] == "succeeded"
    assert run["seen"] == 25
    assert run["new_count"] == 25
    assert run["page"] == 3
    assert run["embedded_count"] == 25
    assert gem_state.header_violations == 0
    # Catalog runs never fetch tender PDFs or attachments.
    assert {path for _, path in gem_state.request_log} == {"/all-bids", "/all-bids-data"}
    assert gem_state.request_log[0] == ("GET", "/all-bids")
    assert [path for _, path in gem_state.request_log].count("/all-bids") == 1

    feed = client.get("/v1/tenders").json()
    assert feed["catalog_version"] == 1
    assert len(feed["items"]) == 25
    assert feed["items"][0]["end_at"] <= feed["items"][-1]["end_at"]
    assert client.get("/v1/health/ready").json()["checks"]["catalog_index"] is True

    hits = search(client, "RO plant")
    assert hits, "expected matches"
    titles = [h["title"] for h in hits[:10]]
    assert all("Hydrochloric" not in t for t in titles[:5])
    assert any("Reverse Osmosis" in t or "RO water" in t for t in titles[:3])
    assert all(0 < h["hybrid_score"] <= 1 for h in hits)


def test_feed_pagination_cursor(client: TestClient, gem_state: FakeGemState) -> None:
    seed(gem_state, 25)
    wait(client, start(client)["run_id"])
    seen: list[str] = []
    cursor = None
    while True:
        params: dict[str, Any] = {"limit": 10}
        if cursor:
            params["cursor"] = cursor
        page = client.get("/v1/tenders", params=params).json()
        seen += [i["bid_number"] for i in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(seen) == len(set(seen)) == 25
    assert client.get("/v1/tenders", params={"cursor": "garbage!"}).status_code == 400


def test_second_refresh_embeds_only_new_or_changed_and_closes_missing(
    client: TestClient, gem_state: FakeGemState
) -> None:
    seed(gem_state, 12)
    wait(client, start(client)["run_id"])
    gem_state.docs[0]["bbt_title"] = ["Changed title RO membrane"]
    gem_state.docs[1]["final_end_date_sort"] = "2031-01-01T09:30:00Z"  # revision change, same search text
    removed = gem_state.docs.pop()
    gem_state.docs.append(make_doc(500, "Brand new UPS battery", "Battery"))
    run = wait(client, start(client)["run_id"])
    assert run["status"] == "succeeded"
    assert run["new_count"] == 1
    assert run["changed_count"] == 2
    assert run["closed_count"] == 1
    assert run["embedded_count"] == 2  # changed title + new row only
    bids = {i["bid_number"] for i in client.get("/v1/tenders").json()["items"]}
    assert removed["b_bid_number"][0].replace("\\/", "/") not in bids
    assert "GEM/2026/B/7000500" in bids
    assert search(client, "membrane")[0]["title"] == "Changed title RO membrane"


def test_moving_num_found_and_shifting_pages_are_handled(client: TestClient, gem_state: FakeGemState) -> None:
    seed(gem_state, 30)
    gem_state.num_found_bonus = 3  # numFound larger than reality: walk must stop on an empty page
    run = wait(client, start(client)["run_id"])
    assert run["status"] == "succeeded"
    assert run["seen"] == 30


def test_failed_run_keeps_old_index(client: TestClient, gem_state: FakeGemState) -> None:
    seed(gem_state, 15)
    wait(client, start(client)["run_id"])
    before = search(client, "UPS")
    gem_state.malformed_list = True
    run = wait(client, start(client)["run_id"])
    assert run["status"] == "failed"
    assert run["error_code"] == "schema_drift"
    assert client.get("/v1/tenders").json()["catalog_version"] == 1
    assert search(client, "UPS") == before


def test_partial_index_write_keeps_published_search_and_resumes_without_refetch(
    client: TestClient, gem_state: FakeGemState, monkeypatch: Any
) -> None:
    import errno

    seed(gem_state, 10)
    assert wait(client, start(client)["run_id"])["status"] == "succeeded"
    before = search(client, "UPS")
    gem_state.docs.append(make_doc(500, "Online UPS 20 KVA", "UPS"))
    objects = client.app.state.container.objects
    put = objects.put_bytes

    def fail_manifest(key: str, data: bytes, content_type: str) -> None:
        if key.endswith("manifest.json"):
            raise OSError(errno.ENOSPC, "private storage path")
        put(key, data, content_type)

    with monkeypatch.context() as patch:
        patch.setattr(objects, "put_bytes", fail_manifest)
        run = wait(client, start(client)["run_id"])
    assert run["status"] == "failed" and run["error_code"] == "index_storage_full"
    assert run["resumable"] and "private storage path" not in str(run)
    assert client.get("/v1/tenders").json()["catalog_version"] == 1
    assert search(client, "UPS") == before
    reads = len(gem_state.request_log)
    run_id = run["run_id"]
    assert client.post(f"/v1/admin/catalog-runs/{run_id}/resume", headers=AUTH).status_code == 202
    assert wait(client, run_id)["status"] == "succeeded"
    assert len(gem_state.request_log) == reads
    assert client.get("/v1/tenders").json()["catalog_version"] == 2
    assert any(item["title"] == "Online UPS 20 KVA" for item in search(client, "UPS"))


def test_transient_errors_retry_then_succeed(client: TestClient, gem_state: FakeGemState) -> None:
    seed(gem_state, 15)
    gem_state.fail_list_pages = {2: 4}  # exceeds inline retries; recovered by run-level retries
    run = wait(client, start(client)["run_id"])
    assert run["status"] == "succeeded"
    assert run["error_count"] >= 1


def test_bot_page_fails_run_and_opens_circuit(client: TestClient, gem_state: FakeGemState) -> None:
    seed(gem_state, 5)
    gem_state.bot_mode = True
    run = wait(client, start(client)["run_id"])
    assert run["status"] == "failed"
    assert run["error_code"] in ("bot_page", "circuit_open")
    calls = len(gem_state.request_log)
    run2 = wait(client, start(client)["run_id"])
    assert run2["error_code"] == "circuit_open"
    assert len(gem_state.request_log) == calls  # no new requests while the circuit is open


def test_idempotent_start_and_conflicts(client: TestClient, gem_state: FakeGemState) -> None:
    seed(gem_state, 5)
    key = str(uuid.uuid4())
    first = start(client, key=key)
    replay = client.post("/v1/admin/catalog/refresh", headers={**AUTH, "Idempotency-Key": key})
    assert replay.status_code == 200
    assert replay.json()["run_id"] == first["run_id"]
    wait(client, first["run_id"])
    other = client.post(
        "/v1/admin/catalog/rebuild",
        headers={**AUTH, "Idempotency-Key": key},
        json={"confirmation": "REBUILD"},
    )
    assert other.status_code == 202  # different scope: rebuild is a separate endpoint
    wait(client, other.json()["run_id"])
    assert client.post("/v1/admin/catalog/refresh", headers=AUTH).status_code == 422


def test_refresh_and_rebuild_are_mutually_exclusive(app_factory: Any, gem_state: FakeGemState) -> None:
    seed(gem_state, 5)
    app = app_factory()
    with TestClient(app) as client:
        catalog = app.state.container.catalog
        from app.api.models import CatalogRunMode

        run, _ = catalog.start(CatalogRunMode.refresh, str(uuid.uuid4()))
        response = client.post(
            "/v1/admin/catalog/rebuild",
            headers={**AUTH, "Idempotency-Key": str(uuid.uuid4())},
            json={"confirmation": "REBUILD"},
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "catalog_run_active"
        catalog.recover_after_restart()
        assert catalog.get(run.run_id).status == "interrupted"


def test_rebuild_requires_confirmation(client: TestClient) -> None:
    for body in ({}, {"confirmation": "rebuild"}, {"confirmation": "YES"}):
        response = client.post(
            "/v1/admin/catalog/rebuild", headers={**AUTH, "Idempotency-Key": str(uuid.uuid4())}, json=body
        )
        assert response.status_code == 422


def test_full_rebuild_reembeds_everything(client: TestClient, gem_state: FakeGemState) -> None:
    seed(gem_state, 12)
    wait(client, start(client)["run_id"])
    run = wait(client, start(client, "rebuild")["run_id"])
    assert run["status"] == "succeeded"
    assert run["mode"] == "rebuild"
    assert run["embedded_count"] == 12
    assert client.get("/v1/tenders").json()["catalog_version"] == 2


def test_cancel_then_resume_from_checkpoint(app_factory: Any, gem_state: FakeGemState, tmp_path: Any) -> None:
    from fixtures_common import fake_gem_overrides
    from support import admin_settings

    seed(gem_state, 40)
    gem_state.fail_list_pages = {3: 3}  # exhausts inline retries; run waits in a visible retry state
    app = app_factory(settings=admin_settings(tmp_path, **fake_gem_overrides(retry_delays_s="5")))
    with TestClient(app) as client:
        run_id = start(client)["run_id"]
        deadline = time.monotonic() + 10
        # Page 3 waits to retry while pages 1, 2 and 4 finish around it.
        while True:
            run = client.get(f"/v1/admin/catalog-runs/{run_id}", headers=AUTH).json()
            if run["phase"] == "walk_retrying" and run["seen"] == 30:
                break
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert client.post(f"/v1/admin/catalog-runs/{run_id}/cancel", headers=AUTH).status_code == 200
        run = wait(client, run_id)
        assert run["status"] == "cancelled"
        assert run["page"] == 3  # pages completed
        assert run["resumable"] is True
        requests_before = len(gem_state.request_log)
        resumed = client.post(f"/v1/admin/catalog-runs/{run_id}/resume", headers=AUTH)
        assert resumed.status_code == 202
        final = wait(client, run_id)
        assert final["status"] == "succeeded"
        assert final["seen"] == 40
        # Resume fetched only the missing page 3, not page 1 and not the finished page 4.
        assert gem_state.request_log[requests_before:] == [("POST", "/all-bids-data")]
        assert [a[0] for a in gem_state.list_arrivals][-1] == 3
        assert client.post(f"/v1/admin/catalog-runs/{run_id}/resume", headers=AUTH).status_code == 409


def test_interrupted_run_resumes_after_restart(app_factory: Any, gem_state: FakeGemState) -> None:
    seed(gem_state, 25)
    app = app_factory()
    with TestClient(app) as client:
        catalog = app.state.container.catalog
        from app.api.models import CatalogRunMode

        run, _ = catalog.start(CatalogRunMode.refresh, str(uuid.uuid4()))
    # Process "dies" with the run marked running; a new process recovers it.
    app2 = app_factory()
    with TestClient(app2) as client:
        listed = client.get("/v1/admin/catalog-runs", headers=AUTH).json()
        assert listed["runs"][0]["status"] == "interrupted"
        assert listed["runs"][0]["resumable"] is True
        assert client.post(f"/v1/admin/catalog-runs/{run.run_id}/resume", headers=AUTH).status_code == 202
        assert wait(client, run.run_id)["status"] == "succeeded"
        status = client.get("/v1/admin/catalog-runs", headers=AUTH).json()["status"]
        assert status["open_tenders"] == 25
        assert status["stale"] is False
        assert status["catalog_version"] == 1


def test_daily_refresh_uses_ist_and_shared_manual_lock(client: TestClient, gem_state: FakeGemState) -> None:
    from datetime import UTC, datetime

    from app.api.models import CatalogRunMode
    from app.db.database import set_setting

    seed(gem_state, 2)
    c = client.app.state.container
    catalog = c.catalog
    before = datetime(2031, 3, 2, 23, 29, tzinfo=UTC)
    due = datetime(2031, 3, 2, 23, 30, tzinfo=UTC)  # 05:00 IST on 3 March
    assert catalog.status().daily_refresh_hour_ist is None and catalog.refresh_if_due(due) is None
    c.settings.catalog_daily_refresh_hour_ist = 5
    assert catalog.status().daily_refresh_hour_ist == 5
    assert catalog.refresh_if_due(before) is None
    manual, _ = catalog.start(CatalogRunMode.refresh, str(uuid.uuid4()))
    assert catalog.refresh_if_due(due) is None
    client.portal.call(catalog.execute, manual.run_id)
    scheduled = client.portal.call(catalog.refresh_if_due, due)
    assert scheduled and wait(client, scheduled)["status"] == "succeeded"
    assert catalog.refresh_if_due(due) is None
    assert len(catalog.list_runs()) == 2
    with c.db.write() as conn:
        set_setting(conn, "last_successful_refresh_at", "2031-03-03T23:45:00Z")
    assert catalog.refresh_if_due(datetime(2031, 3, 4, 0, 0, tzinfo=UTC)) is None
    c.settings.catalog_daily_refresh_hour_ist = -1
    assert catalog.status().daily_refresh_hour_ist is None


def test_search_does_not_mix_generations_during_publish(
    client: TestClient, gem_state: FakeGemState, monkeypatch: Any
) -> None:
    from dataclasses import replace

    from app.db.database import set_setting

    seed(gem_state, 5)
    wait(client, start(client)["run_id"])
    container = client.app.state.container
    service = container.search
    snapshot = container.vectors.snapshot
    assert snapshot and snapshot.catalog_version == 1
    embed = service._embedder.embed_query
    calls = []

    def publish_during_query(query: str) -> Any:
        calls.append(query)
        with container.db.write() as conn:
            set_setting(conn, "catalog_version", "2")
        return embed(query)

    monkeypatch.setattr(service._embedder, "embed_query", publish_during_query)
    # No lexical match. A stale vector must never produce a hit in version 2.
    result = service.search("doesnotmatchanything", 5)
    assert calls == ["doesnotmatchanything"]
    assert result.catalog_version == 2 and not result.hits
    assert service.search("membrane", 5).hits == []
    assert service.search("Osmosis", 5).hits
    container.vectors.swap(replace(snapshot, catalog_version=2))
    assert service.search("doesnotmatchanything", 5).hits


def test_incremental_keeps_unseen_rows_and_publishes_search_together(
    client: TestClient, gem_state: FakeGemState
) -> None:
    from app.catalog.incremental import update_listings
    from app.catalog.index import load_served_index
    from app.db.database import utcnow

    seed(gem_state, 30)
    wait(client, start(client)["run_id"])
    c = client.app.state.container
    full = c.catalog.status().last_successful_refresh_at
    gem_state.docs = [make_doc(1, "Transformer", "Electrical"), make_doc(50, "Solar lantern", "Lighting")]
    now = utcnow()
    assert client.portal.call(update_listings, c, now) == 2
    assert search(client, "GEM/2026/B/7000000")
    assert search(client, "Transformer")[0]["bid_number"] == "GEM/2026/B/7000001"
    assert search(client, "Solar lantern")[0]["bid_number"] == "GEM/2026/B/7000050"
    assert c.catalog.status().last_successful_refresh_at == full
    assert c.catalog.status().open_tenders == 31
    assert c.vectors.snapshot.catalog_version == 2
    assert client.portal.call(update_listings, c, now) == 0
    assert c.catalog.status().catalog_version == 2
    assert load_served_index(c)
    assert c.vectors.snapshot.catalog_version == 2
    assert len(c.vectors.snapshot.positions) == 31
    assert search(client, "Solar lantern")[0]["bid_number"] == "GEM/2026/B/7000050"
    assert wait(client, start(client)["run_id"])["closed_count"] == 29
    assert not search(client, "GEM/2026/B/7000000")
    assert c.vectors.snapshot.catalog_version == 3
    assert {path for _, path in gem_state.request_log} == {"/all-bids", "/all-bids-data"}


def test_incremental_rechecks_extended_bid_outside_recent_pages(
    client: TestClient, gem_state: FakeGemState, monkeypatch: Any
) -> None:
    from datetime import timedelta

    from app.catalog import incremental
    from app.db.database import iso, utcnow

    now = utcnow()
    old = make_doc(101, "Printer", "Equipment", end_at=iso(now - timedelta(minutes=5)))
    gem_state.docs.append(old)
    seed(gem_state, 25)
    c = client.app.state.container
    c.settings.gem_end_date_z_is_ist = False
    wait(client, start(client)["run_id"])
    assert not search(client, "GEM/2026/B/7000101")
    old["final_end_date_sort"] = "2031-05-01T12:00:00Z"
    monkeypatch.setattr(incremental, "CLOSING_PAGES", 1)
    monkeypatch.setattr(incremental, "LATEST_PAGES", 1)
    assert client.portal.call(incremental.update_listings, c, now) == 1
    assert search(client, "GEM/2026/B/7000101")[0]["end_at"] == old["final_end_date_sort"]
    assert c.catalog.status().open_tenders == 26


def test_partial_update_never_publishes_on_failure_or_during_full_run(
    client: TestClient, gem_state: FakeGemState, monkeypatch: Any
) -> None:
    import pytest

    from app.api.models import CatalogRunMode
    from app.catalog.incremental import update_listings
    from app.db.database import get_setting, utcnow
    from app.gem.listing import SchemaDriftError

    seed(gem_state, 10)
    c = client.app.state.container
    wait(client, start(client)["run_id"])
    original = c.vectors.snapshot
    gem_state.malformed_list = True
    with pytest.raises(SchemaDriftError):
        client.portal.call(update_listings, c, utcnow())
    gem_state.malformed_list = False
    gem_state.docs.append(make_doc(61, "Books", "School"))

    def broken(texts: list[str]) -> None:
        raise RuntimeError("model unavailable")

    with monkeypatch.context() as m:
        m.setattr(c.embedder, "embed_documents", broken)
        with pytest.raises(RuntimeError, match="model unavailable"):
            client.portal.call(update_listings, c, utcnow())
    assert c.vectors.snapshot is original
    assert not search(client, "GEM/2026/B/7000061")
    with c.db.read() as conn:
        assert get_setting(conn, "last_incremental_at") is None
    manual, _ = c.catalog.start(CatalogRunMode.refresh, str(uuid.uuid4()))
    assert client.portal.call(update_listings, c, utcnow()) == 0
    assert c.vectors.snapshot is original
    client.portal.call(c.catalog.execute, manual.run_id)
    assert search(client, "GEM/2026/B/7000061")


def test_closed_lookup_404_and_retryable_failures_do_not_block_new_bids(
    client: TestClient, gem_state: FakeGemState, monkeypatch: Any
) -> None:
    from datetime import timedelta

    import pytest

    from app.catalog.incremental import update_listings
    from app.db.database import iso, utcnow
    from app.gem.client import GemListClient
    from app.gem.http import FetchError

    c = client.app.state.container
    c.settings.gem_end_date_z_is_ist = False
    now = utcnow()
    for i in (1, 2):
        gem_state.docs.append(make_doc(i, "Book", "Office", end_at=iso(now - timedelta(minutes=3))))
    wait(client, start(client)["run_id"])
    gem_state.docs = [make_doc(3, "Printer", "Office")]
    calls: list[str] = []

    async def lookup(self: Any, bid: str, **kwargs: Any) -> Any:
        calls.append(bid)
        if bid.endswith("1"):
            raise FetchError("http_404", status=404, retryable=False)
        if len(calls) == 2:
            raise FetchError("timeout", retryable=True)
        return make_doc(2, "Book", "Office", end_at=iso(now + timedelta(days=4)))

    monkeypatch.setattr(GemListClient, "lookup_bid", lookup)
    one, two = "GEM/2026/B/7000001", "GEM/2026/B/7000002"
    assert client.portal.call(update_listings, c, now) == 1
    assert calls == [one, two]
    assert search(client, "GEM/2026/B/7000003")
    assert not search(client, one)
    assert not search(client, two)
    assert client.portal.call(update_listings, c, now + timedelta(minutes=5)) == 1
    assert calls == [one, two, two]
    assert search(client, two)

    async def bad_page(*args: Any, **kwargs: Any) -> Any:
        raise FetchError("http_404", status=404, retryable=False)

    monkeypatch.setattr(GemListClient, "page", bad_page)
    with pytest.raises(FetchError, match="http_404"):
        client.portal.call(update_listings, c, now + timedelta(minutes=10))
    assert c.catalog.status().catalog_version == 3
