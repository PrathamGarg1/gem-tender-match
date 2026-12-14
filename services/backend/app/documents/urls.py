"""SSRF safeguards for URIs found inside untrusted PDFs and for every redirect target."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

APPROVED_HOSTS = frozenset(
    {
        "bidplus.gem.gov.in",
        "fulfilment.gem.gov.in",
        "mkp.gem.gov.in",
        "assets-bg.gem.gov.in",
        "admin.gem.gov.in",
        "gem.gov.in",
    }
)

SKIP_MARKERS = ("gtc/pdfbydate", "downloadomppdfile", "showcatalogue", "/bidsla/")


class UnsafeUrlError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


Resolver = Callable[[str], list[str]]


def system_resolver(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    return sorted({str(info[4][0]) for info in infos})


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


@dataclass(frozen=True)
class UrlPolicy:
    extra_hosts: frozenset[str] = frozenset()
    allow_insecure_test_hosts: bool = False
    resolver: Resolver | None = system_resolver

    def host_allowed(self, host: str) -> bool:
        return host in APPROVED_HOSTS or host in self.extra_hosts or host.endswith(".gem.gov.in")

    def validate(self, url: str) -> str:
        """Return the normalized URL or raise UnsafeUrlError with a stable code."""
        if not url or len(url) > 4096 or any(ord(c) < 32 for c in url):
            raise UnsafeUrlError("url_invalid")
        try:
            parts = urlsplit(url.strip())
            port = parts.port
        except ValueError as exc:
            raise UnsafeUrlError("url_invalid") from exc
        if parts.username is not None or parts.password is not None or "@" in parts.netloc:
            raise UnsafeUrlError("url_userinfo")
        host = (parts.hostname or "").lower().rstrip(".")
        if not host:
            raise UnsafeUrlError("url_no_host")
        if self.allow_insecure_test_hosts and host in ("127.0.0.1", "localhost"):
            if parts.scheme not in ("http", "https"):
                raise UnsafeUrlError("url_scheme")
            return parts.geturl()
        if parts.scheme != "https":
            raise UnsafeUrlError("url_scheme")
        if port not in (None, 443):
            raise UnsafeUrlError("url_port")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise UnsafeUrlError("url_ip_literal")
        if host == "localhost" or host.endswith(".localhost"):
            raise UnsafeUrlError("url_localhost")
        if not self.host_allowed(host):
            raise UnsafeUrlError("url_host_not_approved")
        if self.resolver is not None:
            try:
                addresses = self.resolver(host)
            except OSError as exc:
                raise UnsafeUrlError("url_dns_failed") from exc
            if not addresses or not all(_is_public(a) for a in addresses):
                raise UnsafeUrlError("url_private_destination")
        return parts.geturl()


def is_skipped(url: str) -> bool:
    """Standard GeM documents that are not buyer uploads."""
    lowered = url.lower()
    return any(marker in lowered for marker in SKIP_MARKERS)
