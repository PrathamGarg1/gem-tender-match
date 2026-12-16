"""Independent token bucket, concurrency cap and circuit breaker per GeM host family."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from enum import IntEnum


class Priority(IntEnum):
    INTERACTIVE = 0
    CATALOG = 1


class CircuitOpenError(RuntimeError):
    def __init__(self, family: str, retry_after: float) -> None:
        super().__init__(f"circuit open for {family}")
        self.family = family
        self.retry_after = retry_after


@dataclass
class CircuitBreaker:
    cooldown_s: float
    failure_threshold: int = 10
    failure_cooldown_s: float = 60.0
    clock: Callable[[], float] = time.monotonic
    open_until: float = 0.0
    reason: str | None = None
    consecutive_failures: int = 0

    def is_open(self) -> bool:
        return self.clock() < self.open_until

    def retry_after(self) -> float:
        return max(0.0, self.open_until - self.clock())

    def trip_bot_page(self) -> None:
        """A bot or interstitial page opens the circuit immediately for the full cool-down."""
        self.open_until = self.clock() + self.cooldown_s
        self.reason = "bot_page"

    def record_failure(self) -> None:
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold:
            self.open_until = max(self.open_until, self.clock() + self.failure_cooldown_s)
            self.reason = "consecutive_failures"
            self.consecutive_failures = 0

    def record_success(self) -> None:
        self.consecutive_failures = 0

    def reset(self) -> None:
        self.open_until = 0.0
        self.reason = None
        self.consecutive_failures = 0


@dataclass
class HostLimiter:
    family: str
    rate_per_s: float
    max_in_flight: int
    breaker: CircuitBreaker
    clock: Callable[[], float] = time.monotonic
    _next_start: float = 0.0
    _in_flight: int = 0
    _waiting_interactive: int = 0
    _cond: asyncio.Condition | None = field(default=None, repr=False)
    _start_lock: asyncio.Lock | None = field(default=None, repr=False)

    def _condition(self) -> asyncio.Condition:
        if self._cond is None:
            self._cond = asyncio.Condition()
        return self._cond

    def _lock(self) -> asyncio.Lock:
        if self._start_lock is None:
            self._start_lock = asyncio.Lock()
        return self._start_lock

    @property
    def in_flight(self) -> int:
        return self._in_flight

    @contextlib.asynccontextmanager
    async def slot(self, priority: Priority = Priority.INTERACTIVE) -> AsyncIterator[None]:
        if self.breaker.is_open():
            raise CircuitOpenError(self.family, self.breaker.retry_after())
        cond = self._condition()
        interactive = priority == Priority.INTERACTIVE
        async with cond:
            if interactive:
                self._waiting_interactive += 1
            try:
                # Interactive analysis traffic goes ahead of the low-priority catalog walk.
                await cond.wait_for(
                    lambda: (
                        self._in_flight < self.max_in_flight
                        and (interactive or self._waiting_interactive == 0)
                    )
                )
            finally:
                if interactive:
                    self._waiting_interactive -= 1
            self._in_flight += 1
        try:
            await self._pace()
            if self.breaker.is_open():
                raise CircuitOpenError(self.family, self.breaker.retry_after())
            yield
        finally:
            async with cond:
                self._in_flight -= 1
                cond.notify_all()

    async def _pace(self) -> None:
        """Token bucket with capacity one: request starts are spaced by 1 / rate."""
        async with self._lock():
            # Late wake-ups must not release a burst of previously reserved slots.
            # Only the start is serialized. The network requests may overlap.
            while (wait := self._next_start - self.clock()) > 0:
                await asyncio.sleep(wait)
            interval = 1.0 / self.rate_per_s if self.rate_per_s > 0 else 0.0
            self._next_start = self.clock() + interval


FAMILIES = ("bidplus.gem.gov.in", "fulfilment.gem.gov.in", "mkp.gem.gov.in", "other")
LIST_LANE = "list"


def host_family(host: str) -> str:
    host = host.lower().rstrip(".")
    for family in FAMILIES[:3]:
        if host == family:
            return family
    return "other"


class LimiterRegistry:
    def __init__(
        self,
        *,
        bidplus_rps: float,
        host_rps: float,
        in_flight: dict[str, int],
        cooldown_s: float,
        list_rps: float | None = None,
        list_in_flight: int | None = None,
        list_host: str = "bidplus.gem.gov.in",
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limiters: dict[str, HostLimiter] = {}
        for family in FAMILIES:
            rps = bidplus_rps if family == "bidplus.gem.gov.in" else host_rps
            self._limiters[family] = HostLimiter(
                family=family,
                rate_per_s=rps,
                max_in_flight=in_flight[family],
                breaker=CircuitBreaker(cooldown_s=cooldown_s, clock=clock),
                clock=clock,
            )
        self._list_family = host_family(list_host)
        host_limiter = self._limiters[self._list_family]
        # The list endpoint gets its own rate and concurrency but its host's circuit breaker:
        # a bot page on either stops both.
        self._list = HostLimiter(
            family=self._list_family,
            rate_per_s=list_rps if list_rps is not None else host_limiter.rate_per_s,
            max_in_flight=list_in_flight if list_in_flight is not None else host_limiter.max_in_flight,
            breaker=host_limiter.breaker,
            clock=clock,
        )

    def for_host(self, host: str, lane: str | None = None) -> HostLimiter:
        family = host_family(host)
        if lane == LIST_LANE and family == self._list_family:
            return self._list
        return self._limiters[family]

    @property
    def list_lane(self) -> HostLimiter:
        return self._list

    def family(self, family: str) -> HostLimiter:
        return self._limiters[family]

    def all(self) -> dict[str, HostLimiter]:
        return dict(self._limiters)
