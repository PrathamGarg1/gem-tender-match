from __future__ import annotations

import asyncio
import itertools
import time

import pytest

from app.gem.limiter import (
    CircuitBreaker,
    CircuitOpenError,
    HostLimiter,
    LimiterRegistry,
    Priority,
    host_family,
)


def registry(cooldown: float = 60.0) -> LimiterRegistry:
    return LimiterRegistry(
        bidplus_rps=2.0,
        host_rps=2.0,
        in_flight={"bidplus.gem.gov.in": 4, "fulfilment.gem.gov.in": 4, "mkp.gem.gov.in": 4, "other": 2},
        cooldown_s=cooldown,
    )


def test_host_families() -> None:
    assert host_family("bidplus.gem.gov.in") == "bidplus.gem.gov.in"
    assert host_family("MKP.gem.gov.in.") == "mkp.gem.gov.in"
    assert host_family("assets-bg.gem.gov.in") == "other"


def test_default_in_flight_caps() -> None:
    r = registry()
    assert r.family("bidplus.gem.gov.in").max_in_flight == 4
    assert r.family("other").max_in_flight == 2


async def test_limiters_are_independent_per_host() -> None:
    r = registry()
    r.for_host("bidplus.gem.gov.in").breaker.trip_bot_page()
    with pytest.raises(CircuitOpenError):
        async with r.for_host("bidplus.gem.gov.in").slot():
            pass
    async with r.for_host("mkp.gem.gov.in").slot():
        pass
    async with r.for_host("fulfilment.gem.gov.in").slot():
        pass


async def test_request_starts_are_paced() -> None:
    limiter = HostLimiter("other", rate_per_s=20.0, max_in_flight=4, breaker=CircuitBreaker(60))
    starts: list[float] = []

    async def one() -> None:
        async with limiter.slot():
            starts.append(time.monotonic())

    await asyncio.gather(*(one() for _ in range(5)))
    starts.sort()
    gaps = [b - a for a, b in itertools.pairwise(starts)]
    assert min(gaps) >= 0.04


async def test_late_wakeup_does_not_compress_the_next_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 0.0
    limiter = HostLimiter(
        "other", rate_per_s=2.0, max_in_flight=4, breaker=CircuitBreaker(60), clock=lambda: now
    )

    async def late_sleep(delay: float) -> None:
        nonlocal now
        now += delay + 0.25

    monkeypatch.setattr(asyncio, "sleep", late_sleep)
    starts = []
    for _ in range(3):
        async with limiter.slot():
            starts.append(now)
    assert starts == [0.0, 0.75, 1.5]


async def test_max_in_flight_is_enforced() -> None:
    limiter = HostLimiter("other", rate_per_s=1000.0, max_in_flight=2, breaker=CircuitBreaker(60))
    peak = 0

    async def one() -> None:
        nonlocal peak
        async with limiter.slot():
            peak = max(peak, limiter.in_flight)
            await asyncio.sleep(0.02)

    await asyncio.gather(*(one() for _ in range(6)))
    assert peak == 2


async def test_interactive_traffic_has_priority_over_catalog() -> None:
    limiter = HostLimiter("bidplus", rate_per_s=1000.0, max_in_flight=1, breaker=CircuitBreaker(60))
    order: list[str] = []
    gate = asyncio.Event()

    async def holder() -> None:
        async with limiter.slot(Priority.CATALOG):
            await gate.wait()

    async def worker(name: str, priority: Priority) -> None:
        async with limiter.slot(priority):
            order.append(name)

    hold = asyncio.create_task(holder())
    await asyncio.sleep(0.01)
    catalog = asyncio.create_task(worker("catalog", Priority.CATALOG))
    await asyncio.sleep(0.01)
    interactive = asyncio.create_task(worker("interactive", Priority.INTERACTIVE))
    await asyncio.sleep(0.01)
    gate.set()
    await asyncio.gather(hold, catalog, interactive)
    assert order == ["interactive", "catalog"]


def test_circuit_cooldown_and_failures() -> None:
    now = [0.0]
    breaker = CircuitBreaker(cooldown_s=100, failure_threshold=3, failure_cooldown_s=10, clock=lambda: now[0])
    breaker.trip_bot_page()
    assert breaker.is_open()
    now[0] = 101
    assert not breaker.is_open()
    for _ in range(3):
        breaker.record_failure()
    assert breaker.is_open()
    assert breaker.reason == "consecutive_failures"
