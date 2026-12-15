#!/usr/bin/env python3
"""Serve the two signed packages through the existing /downloads/* load balancer route."""

from __future__ import annotations

import os
import re
import stat
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path("/var/www/onbusiness-downloads")
FILES = {
    "/downloads/onbusiness-tenders.apk": "onbusiness-tenders.apk",
    "/downloads/onbusiness-tenders-direct.apk": "onbusiness-tenders-direct.apk",
}


def byte_range(value: str, size: int) -> tuple[int, int]:
    """Return an inclusive byte range. Android download managers may resume a partial download."""
    match = re.fullmatch(r"bytes=([0-9]{0,19})-([0-9]{0,19})", value.strip())
    if not match or not any(match.groups()):
        raise ValueError("invalid range")
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    else:
        start = max(0, size - int(last))
        end = size - 1
    if start > end:
        raise ValueError("unsatisfiable range")
    return start, end


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "OnBusiness"
    sys_version = ""
    timeout = 45
    root = ROOT

    def log_message(self, _format: str, *args: object) -> None:
        # Do not record addresses or query strings.
        pass

    def do_GET(self) -> None:
        self._serve(True)

    def do_HEAD(self) -> None:
        self._serve(False)

    def _serve(self, body: bool) -> None:
        path = self.path.partition("?")[0]
        if path == "/healthz":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "3")
            self.end_headers()
            if body:
                self.wfile.write(b"ok\n")
            return
        name = FILES.get(path)
        if not name:
            self.send_error(404)
            return
        try:
            handle = os.fdopen(os.open(self.root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb")
        except OSError:
            self.send_error(404)
            return
        with handle:
            info = os.fstat(handle.fileno())
            size = info.st_size
            if not stat.S_ISREG(info.st_mode) or size <= 0:
                self.send_error(404)
                return
            tag = f'"{info.st_ino:x}-{size:x}-{info.st_mtime_ns:x}"'
            requested = (
                self.headers.get("Range") if body and self.headers.get("If-Range", tag) == tag else None
            )
            try:
                first, last = byte_range(requested, size) if requested else (0, size - 1)
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            length = last - first + 1
            self.send_response(206 if requested else 200)
            if requested:
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", "application/vnd.android.package-archive")
            self.send_header("Content-Length", str(length))
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("ETag", tag)
            self.end_headers()
            if not body:
                return
            handle.seek(first)
            try:
                while length > 0:
                    chunk = handle.read(min(length, 512 * 1024))
                    if not chunk:
                        self.close_connection = True
                        break
                    self.wfile.write(chunk)
                    length -= len(chunk)
            except (ConnectionResetError, BrokenPipeError):
                self.close_connection = True


if __name__ == "__main__":
    # Production binds to the private EC2 address targeted by the load balancer.
    address = os.environ.get("ONBUSINESS_APK_BIND", "127.0.0.1")
    with ThreadingHTTPServer((address, 8088), Handler) as server:
        server.serve_forever()
