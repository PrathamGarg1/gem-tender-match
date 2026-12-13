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

# GeM asking us to slow down. The gate halves its concurrency, waits out Retry-After (or the
# open circuit), and ramps back up once responses are clean again.
BACKOFF_CODES = frozenset({"http_429", "circuit_open"})
# A session or bot-detection problem that hammering would make worse. Any of these drops the
# walk to one request at a time for the rest of the run.
SERIAL_CODES = frozenset({"http_403", "html_response", "login_page", "bot_page"})
THROTTLE_CODES = BACKOFF_CODES | SERIAL_CODES
# Back-off retries per page that wait only for the gate pause before the run-level delays.
QUICK_BACKOFF_RETRIES = 5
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
    """AIMD cap on concurrent list requests.

    The cap starts at `initial` and grows by one after every `limit` clean responses (one more
    request per round trip), up to `limit_max`. A 429 or an open circuit halves it, pauses new
    starts for the server's Retry-After (or `default_pause_s`), and holds off growth for
    `cooldown_s`. Responses to requests sent before a back-off do not halve it again, so one
    burst of 429s costs one halving. A 403, HTML, login or bot page, or a pause longer than
    `max_pause_s`, drops the walk to one request at a time, spaced by `serial_interval_s`, for
    the rest of the run.
    """

    def __init__(
        self,
        limit_max: int,
        serial_interval_s: float,
        *,
        initial: int | None = None,
        cooldown_s: float = 30.0,
        default_pause_s: float = 5.0,
        max_pause_s: float = 120.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit_max = max(1, limit_max)
        self.limit = min(self.limit_max, max(1, initial if initial is not None else limit_max))
        self.serial_interval_s = serial_interval_s
        self.cooldown_s = cooldown_s
        self.default_pause_s = default_pause_s
        self.max_pause_s = max_pause_s
        self.serial = False
        self.serial_reason: str | None = None
        self.backoffs = 0
        self.last_backoff_reason: str | None = None
        self.peak_limit = self.limit
        self.in_flight = 0
        self.max_in_flight = 0
        self._clock = clock
        self._clean = 0
        self._epoch = 0
        self._paused_until = 0.0
        self._grow_after = 0.0
        self._next_start = 0.0
        self._cond = asyncio.Condition()

    @property
    def degraded(self) -> bool:
        return self.serial or self.backoffs > 0

    def pause_remaining(self) -> float:
        return max(0.0, self._paused_until - self._clock())

    def go_serial(self, reason: str) -> None:
        if self.serial:
            return
        self.serial = True
        self.serial_reason = reason
        self.limit = 1
        log.warning(
            "GeM pushed back; catalog walk drops to one request at a time", extra={"error_code": reason}
        )

    def back_off(self, reason: str, epoch: int, retry_after: float | None) -> None:
        if self.serial:
            return  # serial spacing and the run-level retry delays already govern
        pause = self.default_pause_s if retry_after is None else max(retry_after, 0.0)
        if pause > self.max_pause_s:
            # Not a request to slow down but an outage (a long Retry-After, or a circuit opened by
            # a bot page): one request at a time, with the run-level retry delays.
            self.go_serial(reason)
            return
        now = self._clock()
        self._paused_until = max(self._paused_until, now + pause)
        self._grow_after = max(self._grow_after, self._paused_until + self.cooldown_s)
        self._clean = 0
        if epoch != self._epoch:
            return  # sent before the last back-off, which already accounted for it
        self._epoch += 1
        self.backoffs += 1
        self.last_backoff_reason = reason
        self.limit = max(1, self.limit // 2)
        log.warning(
            "GeM asked the catalog walk to slow down; halving concurrency",
            extra={"error_code": reason, "concurrency": self.limit, "pause_s": round(pause, 1)},
        )

    def _succeeded(self, epoch: int) -> None:
        if self.serial or epoch != self._epoch or self._clock() < self._grow_after:
            return
        self._clean += 1
        if self._clean >= self.limit and self.limit < self.limit_max:
            self.limit += 1
            self._clean = 0
            self.peak_limit = max(self.peak_limit, self.limit)

    def record(self, exc: BaseException, epoch: int) -> None:
        code = getattr(exc, "code", None)
        if code in SERIAL_CODES:
            self.go_serial(code)
        elif code in BACKOFF_CODES:
            self.back_off(code, epoch, getattr(exc, "retry_after", None))

    @contextlib.asynccontextmanager
    async def slot(self) -> AsyncIterator[int]:
        """Waits for a free slot and for any back-off pause to end; yields the back-off epoch."""
        async with self._cond:
            while True:
                if self.in_flight >= self.limit:
                    await self._cond.wait()
                    continue
                pause = self._paused_until - self._clock()
                if pause <= 0:
                    break
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._cond.wait(), pause)
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
            wait = 0.0
            if self.serial:
                now = self._clock()
                wait = max(0.0, self._next_start - now)
                self._next_start = max(now, self._next_start) + self.serial_interval_s
            epoch = self._epoch
        try:
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                yield epoch
            except BaseException as exc:
                self.record(exc, epoch)
                raise
            self._succeeded(epoch)
        finally:
            async with self._cond:
                self.in_flight -= 1
                self._cond.notify_all()
