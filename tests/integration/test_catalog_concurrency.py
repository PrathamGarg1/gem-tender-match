"""Concurrent catalog walk against the fake GeM: one shared session, adaptive back-off and
crash-safe resume."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from fakes.fake_gem import FakeGemState, make_doc
from fastapi.testclient import TestClient
from fixtures_common import fake_gem_overrides
from support import admin_settings
from test_catalog_refresh import AUTH, start, wait


def seed(state: FakeGemState, n: int) -> None:
    for i in range(n):
        state.docs.append(make_doc(i, f"Online UPS lot {i}", "Uninterruptible Power Supply"))


def settings(tmp_path: Any, **extra: Any) -> Any:
    values = {"gem_list_concurrency": 8, "gem_list_rps": 50.0, **extra}
    return admin_settings(tmp_path, **fake_gem_overrides(**values))


def test_walk_fetches_pages_concurrently_with_one_session(
    app_factory: Any, gem_state: FakeGemState, tmp_path: Any
) -> None:
    seed(gem_state, 200)
    gem_state.list_delay_s = 0.3  # slow enough that the rate cap is not what limits concurrency
    with TestClient(app_factory(settings=settings(tmp_path))) as client:
        run = wait(client, start(client)["run_id"])
    assert run["status"] == "succeeded"
    assert run["seen"] == 200
    assert run["page"] == 20
    assert 4 <= gem_state.max_list_in_flight <= 8
    # Page 1 goes alone, then every page exactly once.
    assert gem_state.list_arrivals[0][0] == 1 and gem_state.list_arrivals[0][2] == 1
    assert sorted(a[0] for a in gem_state.list_arrivals) == list(range(1, 21))
    # All fetchers share one GeM session and CSRF token.
    assert [p for _, p in gem_state.request_log].count("/all-bids") == 1
    assert len(gem_state.issued_tokens) == 1
    assert gem_state.header_violations == 0


def test_concurrency_never_exceeds_the_setting(
    app_factory: Any, gem_state: FakeGemState, tmp_path: Any
) -> None:
    seed(gem_state, 200)
    gem_state.list_delay_s = 0.2
    with TestClient(app_factory(settings=settings(tmp_path, gem_list_concurrency=3))) as client:
        run = wait(client, start(client)["run_id"])
    assert run["status"] == "succeeded"
    assert gem_state.max_list_in_flight == 3


def test_rejected_token_is_refreshed_once_for_all_fetchers(
    app_factory: Any, gem_state: FakeGemState, tmp_path: Any
) -> None:
    seed(gem_state, 200)
    gem_state.list_delay_s = 0.02
    app = app_factory(settings=settings(tmp_path))
    with TestClient(app) as client:
        wait(client, start(client)["run_id"])
        gem_state.revoke_tokens()
        run = wait(client, start(client)["run_id"])
    assert run["status"] == "succeeded"
    # One session for the first run and one refresh for the second, not one per fetcher.
    assert len(gem_state.issued_tokens) == 2


def test_429_drops_to_one_request_at_a_time_and_backs_off(
    app_factory: Any, gem_state: FakeGemState, tmp_path: Any
) -> None:
    seed(gem_state, 300)
    gem_state.list_delay_s = 0.02
    gem_state.throttle_list_pages = {5: 1}
    app = app_factory(settings=settings(tmp_path, retry_delays_s="1,1", gem_bidplus_rps=50.0))
    with TestClient(app) as client:
        run = wait(client, start(client)["run_id"], timeout=60)
    assert run["status"] == "succeeded"
    assert run["seen"] == 300
    assert run["error_count"] == 1

    arrivals = gem_state.list_arrivals
    throttled_at = next(i for i, a in enumerate(arrivals) if a[3] == 429)
    assert arrivals[throttled_at][0] == 5
    after = arrivals[throttled_at + 1 :]
    # Requests already in flight finish; after that GeM sees one request at a time.
    stragglers = [a for a in after if a[2] > 1]
    assert len(stragglers) < 8
    assert all(a[2] == 1 for a in after[8:])
    assert len(after) > 8
    # The 429 is not retried inline: the next request for page 5 waits out the run-level delay.
    retry = next(a for a in after if a[0] == 5)
    assert retry[1] - arrivals[throttled_at][1] >= 1.0
    assert sorted(a[0] for a in arrivals if a[3] == 200) == list(range(1, 31))


def test_resume_after_crash_mid_walk_skips_no_pages(
    app_factory: Any, gem_state: FakeGemState, tmp_path: Any
) -> None:
    seed(gem_state, 200)
    gem_state.list_delay_s = 0.01
    gem_state.hold_list_pages = {7}
    app = app_factory(settings=settings(tmp_path))
    with TestClient(app) as client:
        catalog = app.state.container.catalog
        from app.api.models import CatalogRunMode

        run, _ = catalog.start(CatalogRunMode.refresh, str(uuid.uuid4()))
        future = client.portal.start_task_soon(catalog.execute, run.run_id)
        deadline = time.monotonic() + 20
        while True:
            row = catalog._load(run.run_id)
            checkpoint = json.loads(row["checkpoint_json"])
            if len(checkpoint.get("done", [])) >= 8:
                break
            assert time.monotonic() < deadline
            time.sleep(0.01)
        # The process dies mid-walk: no status update, page 7 and maybe others still in flight.
        future.cancel()
        crashed = catalog._load(run.run_id)
        assert crashed["status"] == "running"
    checkpoint = json.loads(crashed["checkpoint_json"])
    assert checkpoint["watermark"] == 6
    finished = set(range(1, 7)) | set(checkpoint["done"])
    assert 7 not in finished

    gem_state.hold_list_pages = set()
    served_before = len(gem_state.list_arrivals)
    app2 = app_factory(settings=settings(tmp_path))
    with TestClient(app2) as client:
        assert client.post(f"/v1/admin/catalog-runs/{run.run_id}/resume", headers=AUTH).status_code == 202
        final = wait(client, run.run_id)
    assert final["status"] == "succeeded"
    assert final["seen"] == 200
    refetched = sorted(a[0] for a in gem_state.list_arrivals[served_before:])
    # Exactly the pages the checkpoint did not record: none skipped, none fetched twice.
    assert refetched == sorted(set(range(1, 21)) - finished)
    assert 7 in refetched
