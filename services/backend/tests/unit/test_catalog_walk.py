from __future__ import annotations

import asyncio
import contextlib
import itertools

from app.catalog.walk import BACKOFF_CODES, SERIAL_CODES, THROTTLE_CODES, AdaptiveGate, WalkProgress
from app.gem.http import parse_retry_after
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
    assert {"http_429", "circuit_open"} == BACKOFF_CODES
    assert {"http_403", "html_response", "login_page", "bot_page"} == SERIAL_CODES
    assert "http_503" not in THROTTLE_CODES


class Push(Exception):
    def __init__(self, code: str, retry_after: float | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


async def run(gate: AdaptiveGate, n: int, *, hold: float = 0.0) -> list[int]:
    """n requests through the gate; returns the in-flight count seen by each."""
    active = 0
    seen: list[int] = []

    async def request() -> None:
        nonlocal active
        async with gate.slot():
            active += 1
            seen.append(active)
            await asyncio.sleep(hold)
            active -= 1

    await asyncio.gather(*(request() for _ in range(n)))
    return seen


async def test_gate_starts_low_and_grows_additively_to_the_cap() -> None:
    gate = AdaptiveGate(20, 0.0, initial=4)
    assert gate.limit == 4
    for _ in range(4):
        await run(gate, 1)
    assert gate.limit == 5  # one more after a full round of clean responses
    await run(gate, 5)
    assert gate.limit == 6
    await run(gate, 500, hold=0.001)
    assert gate.limit == 20 and gate.peak_limit == 20
    assert gate.max_in_flight <= 20
    assert AdaptiveGate(3, 0.0, initial=10).limit == 3


async def test_429_halves_once_per_burst_and_honours_retry_after() -> None:
    gate = AdaptiveGate(20, 0.0, initial=16, cooldown_s=0.0)
    epochs = []
    for _ in range(3):
        async with gate.slot() as epoch:
            epochs.append(epoch)
    # Three requests sent at the same epoch all come back 429: one halving, not three.
    for epoch in epochs:
        gate.record(Push("http_429", retry_after=0.2), epoch)
    assert gate.limit == 8 and gate.backoffs == 1 and not gate.serial
    assert 0.15 < gate.pause_remaining() <= 0.2

    loop = asyncio.get_running_loop()
    began = loop.time()
    await run(gate, 1)
    assert loop.time() - began >= 0.15  # no request starts during the Retry-After pause

    # A 429 for a request sent after the back-off halves again.
    async with gate.slot() as epoch:
        pass
    gate.record(Push("http_429"), epoch)
    assert gate.limit == 4 and gate.backoffs == 2
    gate.back_off("http_429", gate._epoch, None)
    gate.back_off("http_429", gate._epoch, None)
    gate.back_off("http_429", gate._epoch, None)
    assert gate.limit == 1  # never below one


async def test_gate_recovers_after_the_cooldown() -> None:
    gate = AdaptiveGate(20, 0.0, initial=8, cooldown_s=0.2, default_pause_s=0.0)
    with contextlib.suppress(Push):
        async with gate.slot():
            raise Push("http_429")
    assert gate.limit == 4
    await run(gate, 40)
    assert gate.limit == 4  # clean responses during the cooldown do not grow it
    await asyncio.sleep(0.25)
    await run(gate, 40, hold=0.001)
    assert gate.limit > 4 and not gate.serial


async def test_open_circuit_backs_off_for_its_remaining_time() -> None:
    gate = AdaptiveGate(20, 0.0, initial=6)
    gate.record(Push("circuit_open", retry_after=60.0), 0)
    assert gate.limit == 3 and not gate.serial
    assert 59 < gate.pause_remaining() <= 60


async def test_a_long_pause_is_an_outage_and_goes_serial() -> None:
    gate = AdaptiveGate(20, 0.0, initial=6, max_pause_s=120.0)
    gate.record(Push("circuit_open", retry_after=1800.0), 0)
    assert gate.serial and gate.limit == 1 and gate.pause_remaining() == 0.0


async def test_session_problems_drop_to_one_for_the_rest_of_the_run() -> None:
    gate = AdaptiveGate(5, 0.0)
    assert max(await run(gate, 20, hold=0.01)) == 5
    with contextlib.suppress(Push):
        async with gate.slot():
            raise Push("http_403")
    assert gate.serial and gate.limit == 1 and gate.serial_reason == "http_403"
    gate.go_serial("bot_page")
    assert gate.serial_reason == "http_403"
    assert max(await run(gate, 30, hold=0.001)) == 1
    assert gate.limit == 1  # never grows back
    gate.record(Push("circuit_open", retry_after=1800.0), gate._epoch)
    assert gate.limit == 1 and gate.pause_remaining() == 0.0  # the run-level delays govern


async def test_serial_gate_spaces_request_starts() -> None:
    gate = AdaptiveGate(5, serial_interval_s=0.05)
    gate.go_serial("html_response")
    loop = asyncio.get_running_loop()
    starts: list[float] = []

    async def request() -> None:
        async with gate.slot():
            starts.append(loop.time())

    await asyncio.gather(*(request() for _ in range(4)))
    gaps = [b - a for a, b in itertools.pairwise(starts)]
    assert min(gaps) >= 0.04


def test_retry_after_parsing() -> None:
    assert parse_retry_after("7") == 7.0
    assert parse_retry_after(None) is None and parse_retry_after("soon") is None
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:10 GMT", now=1445412480.0) == 10.0
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT", now=1445412490.0) == 0.0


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
