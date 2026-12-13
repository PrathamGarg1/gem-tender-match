"""Concurrent catalog walk support: page checkpoint and the adaptive concurrency gate."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

# GeM pushing back, or a session problem that hammering would make worse. Any of these drops
# the walk to one request at a time for the rest of the run.
THROTTLE_CODES = frozenset(
    {"http_429", "http_403", "html_response", "login_page", "bot_page", "circuit_open"}
)
DEFAULT_PAGE_SIZE = 10


@dataclass
class WalkProgress:
    """Completed list pages: every page up to the watermark, plus finished pages above it.

    Pages finish out of order, so a crash can leave holes above the watermark. Resume fetches
    every page that is not recorded here, so it never skips one.
    """

    watermark: int = 0
    done: set[int] = field(default_factory=set)
    page_size: int = DEFAULT_PAGE_SIZE

    @classmethod
    def from_checkpoint(cls, checkpoint: dict[str, Any]) -> WalkProgress:
        page_size = int(checkpoint.get("page_size") or DEFAULT_PAGE_SIZE)
        if "watermark" in checkpoint:
            progress = cls(int(checkpoint["watermark"]), set(), page_size)
            for page in checkpoint.get("done") or []:
                progress.complete(int(page))
            return progress
        # Sequential checkpoints from before concurrent walks: {"next_page": n}.
        return cls(max(0, int(checkpoint.get("next_page", 1)) - 1), set(), page_size)

    def complete(self, page: int) -> None:
        if page > self.watermark:
            self.done.add(page)
        while self.watermark + 1 in self.done:
            self.watermark += 1
            self.done.discard(self.watermark)

    def is_done(self, page: int) -> bool:
        return page <= self.watermark or page in self.done

    @property
    def completed(self) -> int:
        return self.watermark + len(self.done)

    def to_checkpoint(self) -> dict[str, Any]:
        return {"watermark": self.watermark, "done": sorted(self.done), "page_size": self.page_size}


class AdaptiveGate:
    """Caps concurrent list requests. throttle() drops the cap to one for the rest of the run
    and spaces request starts by throttled_interval_s."""

    def __init__(
        self,
        limit: int,
        throttled_interval_s: float,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit = max(1, limit)
        self.throttled_interval_s = throttled_interval_s
        self.throttled = False
        self.throttle_reason: str | None = None
        self.in_flight = 0
        self.max_in_flight = 0
        self._clock = clock
        self._next_start = 0.0
        self._cond = asyncio.Condition()

    def throttle(self, reason: str) -> None:
        if self.throttled:
            return
        self.throttled = True
        self.throttle_reason = reason
        self.limit = 1
        log.warning(
            "GeM pushed back; catalog walk drops to one request at a time", extra={"error_code": reason}
        )

    @contextlib.asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        async with self._cond:
            await self._cond.wait_for(lambda: self.in_flight < self.limit)
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
            wait = 0.0
            if self.throttled:
                now = self._clock()
                wait = max(0.0, self._next_start - now)
                self._next_start = max(now, self._next_start) + self.throttled_interval_s
        try:
            if wait > 0:
                await asyncio.sleep(wait)
            yield
        finally:
            async with self._cond:
                self.in_flight -= 1
                self._cond.notify_all()
