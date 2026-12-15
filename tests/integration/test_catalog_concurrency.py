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


def start_with_parallel_pages(client: TestClient, state: FakeGemState, expected: int) -> dict[str, Any]:
    # Delay the first wave until all its requests arrive. Fixed-duration sleeps
    # can finish too early on a busy runner and mask genuine parallelism.
    state.hold_list_pages = set(range(2, expected + 2))
    try:
        run_id = start(client)["run_id"]
        deadline = time.monotonic() + 15
        while state.list_in_flight < expected:
            assert time.monotonic() < deadline, f"Only {state.max_list_in_flight} concurrent list requests"
            time.sleep(0.01)
    finally:
        state.hold_list_pages.clear()
    return wait(client, run_id)


def test_walk_fetches_pages_concurrently_with_one_session(
    app_factory: Any, gem_state: FakeGemState, tmp_path: Any
) -> None:
    seed(gem_state, 200)
    with TestClient(app_factory(settings=settings(tmp_path))) as client:
        run = start_with_parallel_pages(client, gem_state, 4)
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
    with TestClient(app_factory(settings=settings(tmp_path, gem_list_concurrency=3))) as client:
        run = start_with_parallel_pages(client, gem_state, 3)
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


def test_walk_starts_low_and_ramps_up(app_factory: Any, gem_state: FakeGemState, tmp_path: Any) -> None:
    seed(gem_state, 600)
    gem_state.list_delay_s = 0.05
    app = app_factory(settings=settings(tmp_path, gem_list_initial_concurrency=2, gem_list_rps=1000.0))
    with TestClient(app) as client:
        run = wait(client, start(client)["run_id"], timeout=60)
    assert run["status"] == "succeeded" and run["error_count"] == 0
    in_flight = [a[2] for a in gem_state.list_arrivals]
    assert max(in_flight[:4]) <= 2
    assert gem_state.max_list_in_flight == 8


def test_429_halves_concurrency_honours_retry_after_and_recovers(
    app_factory: Any, gem_state: FakeGemState, tmp_path: Any
) -> None:
    """The production failure: GeM refuses a burst. The walk backs off, then ramps back up
    instead of staying at one request at a time."""
    seed(gem_state, 1200)
    gem_state.list_delay_s = 0.05
    gem_state.throttle_above_in_flight = 5
    gem_state.list_retry_after = "1"
    values = {
        "gem_list_concurrency": 16,
        "gem_list_initial_concurrency": 8,
        "gem_list_backoff_cooldown_s": 0.5,
        "retry_delays_s": "30,30",
        "gem_bidplus_rps": 50.0,
        "gem_list_rps": 1000.0,
    }
    with TestClient(app_factory(settings=settings(tmp_path, **values))) as client:
        run = wait(client, start(client)["run_id"], timeout=90)
    assert run["status"] == "succeeded"
    assert run["seen"] == 1200

    arrivals = gem_state.list_arrivals
    assert sorted(a[0] for a in arrivals if a[3] == 200) == list(range(1, 121))
    first = next(i for i, a in enumerate(arrivals) if a[3] == 429)
    # Retry-After: 1 is honoured: nothing new reaches GeM for a second after the first 429
    # burst, apart from requests that were already on the wire.
    burst_end = max(a[1] for a in arrivals[first:] if a[1] - arrivals[first][1] < 0.2)
    resumed = next(a[1] for a in arrivals[first:] if a[1] > burst_end)
    assert resumed - arrivals[first][1] >= 0.9
    # Not a permanent drop to serial: later pages still run several at a time.
    later = [a[2] for a in arrivals[len(arrivals) // 2 :] if a[3] == 200]
    assert max(later) >= 3
    # Backing off keeps the walk near the server's limit instead of hammering it.
    throttled = sum(1 for a in arrivals if a[3] == 429)
    assert throttled < len(arrivals) // 4
    # Run-level 30 s retry delays were never needed; the quick back-off path handled it.
    assert run["error_count"] == throttled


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
    gem_state.hold_list_pages = set()
    served_before = len(gem_state.list_arrivals)
    app2 = app_factory(settings=settings(tmp_path))
    with TestClient(app2) as client:
        # Cancellation is asynchronous. Only inspect the committed checkpoint after
        # the first app has fully stopped, before the second process resumes.
        crashed = app2.state.container.catalog._load(run.run_id)
        assert crashed["status"] == "interrupted"
        checkpoint = json.loads(crashed["checkpoint_json"])
        assert checkpoint["watermark"] == 6
        finished = set(range(1, 7)) | set(checkpoint["done"])
        assert 7 not in finished
        assert client.post(f"/v1/admin/catalog-runs/{run.run_id}/resume", headers=AUTH).status_code == 202
        final = wait(client, run.run_id)
    assert final["status"] == "succeeded"
    assert final["seen"] == 200
    refetched = sorted(a[0] for a in gem_state.list_arrivals[served_before:])
    # Exactly the pages the checkpoint did not record: none skipped, none fetched twice.
    assert refetched == sorted(set(range(1, 21)) - finished)
    assert 7 in refetched
