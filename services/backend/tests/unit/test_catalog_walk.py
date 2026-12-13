from __future__ import annotations

import asyncio
import itertools

from app.catalog.walk import THROTTLE_CODES, AdaptiveGate, WalkProgress
from app.gem.limiter import LIST_LANE, LimiterRegistry


def test_progress_tracks_out_of_order_pages() -> None:
    progress = WalkProgress()
    for page in (1, 3, 4, 6):
        progress.complete(page)
    assert progress.watermark == 1
    assert progress.done == {3, 4, 6}
    assert progress.completed == 4
    assert not progress.is_done(2) and not progress.is_done(5)
    progress.complete(2)
    assert progress.watermark == 4 and progress.done == {6}
    restored = WalkProgress.from_checkpoint(progress.to_checkpoint())
    assert restored == progress


def test_progress_reads_sequential_checkpoints() -> None:
    progress = WalkProgress.from_checkpoint({"next_page": 3})
    assert progress.watermark == 2 and progress.done == set()
    assert WalkProgress.from_checkpoint({}).watermark == 0
    assert WalkProgress.from_checkpoint({"watermark": 2, "done": [3, 5], "page_size": 25}) == WalkProgress(
        3, {5}, 25
    )


def test_throttle_codes_cover_gem_push_back() -> None:
    assert {"http_429", "http_403", "html_response", "bot_page"} <= THROTTLE_CODES
    assert "http_503" not in THROTTLE_CODES


async def test_gate_caps_concurrency_then_drops_to_one() -> None:
    gate = AdaptiveGate(5, throttled_interval_s=0.0)
    active = 0
    peaks: list[int] = []

    async def request() -> None:
        nonlocal active
        async with gate.slot():
            active += 1
            peaks.append(active)
            await asyncio.sleep(0.01)
            active -= 1

    await asyncio.gather(*(request() for _ in range(20)))
    assert max(peaks) == 5
    gate.throttle("http_429")
    assert gate.limit == 1 and gate.throttle_reason == "http_429"
    gate.throttle("bot_page")
    assert gate.throttle_reason == "http_429"
    peaks.clear()
    await asyncio.gather(*(request() for _ in range(5)))
    assert max(peaks) == 1


async def test_throttled_gate_spaces_request_starts() -> None:
    gate = AdaptiveGate(5, throttled_interval_s=0.05)
    gate.throttle("http_429")
    loop = asyncio.get_running_loop()
    starts: list[float] = []

    async def request() -> None:
        async with gate.slot():
            starts.append(loop.time())

    await asyncio.gather(*(request() for _ in range(4)))
    gaps = [b - a for a, b in itertools.pairwise(starts)]
    assert min(gaps) >= 0.04


def test_list_lane_has_its_own_limits_and_shares_the_breaker() -> None:
    registry = LimiterRegistry(
        bidplus_rps=2.0,
        host_rps=2.0,
        in_flight={"bidplus.gem.gov.in": 4, "fulfilment.gem.gov.in": 4, "mkp.gem.gov.in": 4, "other": 2},
        cooldown_s=60.0,
        list_rps=20.0,
        list_in_flight=20,
    )
    lane = registry.for_host("bidplus.gem.gov.in", LIST_LANE)
    pdfs = registry.for_host("bidplus.gem.gov.in")
    assert lane is not pdfs
    assert (lane.rate_per_s, lane.max_in_flight) == (20.0, 20)
    assert (pdfs.rate_per_s, pdfs.max_in_flight) == (2.0, 4)
    assert lane.breaker is pdfs.breaker
    # The lane applies only to the list host.
    assert registry.for_host("mkp.gem.gov.in", LIST_LANE) is registry.family("mkp.gem.gov.in")


def test_list_rate_defaults_to_the_concurrency() -> None:
    from app.config.settings import Settings
    from app.gem.http import GemHttp

    lane = GemHttp(Settings(app_env="test", gem_list_concurrency=50)).limiters.list_lane
    assert (lane.rate_per_s, lane.max_in_flight) == (50.0, 50)
    lane = GemHttp(Settings(app_env="test", gem_list_rps=5.0)).limiters.list_lane
    assert (lane.rate_per_s, lane.max_in_flight) == (5.0, 20)
    pdfs = GemHttp(Settings(app_env="test")).limiters.for_host("bidplus.gem.gov.in")
    assert (pdfs.rate_per_s, pdfs.max_in_flight) == (2.0, 4)
