"""In-memory per-source-IP limits.

The IP is represented only by a daily rotating HMAC held in memory. Counters may
reset on process restart; persistent global ceilings (queue size, daily tokens)
still bound cost.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque

from fastapi import Request


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_seconds: float, max_keys: int = 100_000) -> None:
        self.limit = limit
        self.window = window_seconds
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys

    def check(self, key: str, *, consume: bool = True, now: float | None = None) -> int | None:
        """Return None when allowed, otherwise seconds until a slot frees up."""
        now = time.monotonic() if now is None else now
        with self._lock:
            events = self._events.get(key)
            if events is None:
                if len(self._events) >= self._max_keys:
                    self._evict(now)
                events = deque()
                self._events[key] = events
            while events and events[0] <= now - self.window:
                events.popleft()
            if len(events) >= self.limit:
                return max(1, math.ceil(events[0] + self.window - now))
            if consume:
                events.append(now)
            return None

    def _evict(self, now: float) -> None:
        stale = [k for k, v in self._events.items() if not v or v[-1] <= now - self.window]
        for k in stale:
            del self._events[k]
        if len(self._events) >= self._max_keys:
            self._events.clear()


def client_ip(request: Request, trusted_hops: int) -> str:
    """Trusted client IP: the ALB appends the peer address as the last X-Forwarded-For entry."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and trusted_hops > 0:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if len(parts) >= trusted_hops:
            return parts[-trusted_hops]
    return request.client.host if request.client else "unknown"
