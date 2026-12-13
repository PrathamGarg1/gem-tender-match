from __future__ import annotations

from fastapi import Request

from app.api.errors import rate_limited
from app.api.ratelimit import SlidingWindowLimiter, client_ip
from app.container import Container


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


def ip_key(request: Request, container: Container) -> str:
    return container.hasher.ip_bucket(client_ip(request, container.settings.trusted_proxy_hops))


def enforce(limiter: SlidingWindowLimiter, key: str, *, consume: bool = True) -> None:
    retry = limiter.check(key, consume=consume)
    if retry is not None:
        raise rate_limited("rate_limited", retry, "Too many requests. Please try again shortly.")
