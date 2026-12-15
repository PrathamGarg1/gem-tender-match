from __future__ import annotations

from http.server import ThreadingHTTPServer
from pathlib import Path
from runpy import run_path
from threading import Thread

import httpx
import pytest

server = run_path(str(Path(__file__).resolve().parents[4] / "scripts/deploy/serve_android.py"))


@pytest.mark.parametrize(
    ("value", "expected"),
    [("bytes=1-3", (1, 3)), ("bytes=2-", (2, 5)), ("bytes=-3", (3, 5)), ("bytes=0-99", (0, 5))],
)
def test_download_range(value: str, expected: tuple[int, int]) -> None:
    assert server["byte_range"](value, 6) == expected


@pytest.mark.parametrize("value", ["bytes=-", "bytes=-0", "bytes=7-", "bytes=3-1", "bytes=1-2,4-5"])
def test_reject_bad_download_range(value: str) -> None:
    with pytest.raises(ValueError):
        server["byte_range"](value, 6)


def test_original_and_direct_are_separate_and_resumable(tmp_path: Path) -> None:
    primary = "onbusiness-tenders.apk"
    direct = "onbusiness-tenders-direct.apk"
    (tmp_path / primary).write_bytes(b"original")
    handler = type("FixtureHandler", (server["Handler"],), {"root": tmp_path})
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as httpd:
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{httpd.server_port}", trust_env=False) as client:
                assert client.get("/healthz").text == "ok\n"
                assert client.get("/downloads/" + primary).content == b"original"
                path = "/downloads/" + direct
                assert client.head(path).status_code == 404
                (tmp_path / direct).write_bytes(b"direct")
                head = client.head(path)
                assert head.status_code == 200 and head.content == b""
                assert head.headers["Content-Length"] == "6"
                assert head.headers["Content-Type"] == "application/vnd.android.package-archive"
                assert direct in head.headers["Content-Disposition"]
                part = client.get(path, headers={"Range": "bytes=2-", "If-Range": head.headers["ETag"]})
                assert part.status_code == 206 and part.content == b"rect"
                assert part.headers["Content-Range"] == "bytes 2-5/6"
                assert client.get(path, headers={"Range": "bytes=7-"}).status_code == 416
                changed = client.get(path, headers={"Range": "bytes=2-", "If-Range": '"old"'})
                assert changed.status_code == 200 and changed.content == b"direct"
                assert client.get("/downloads/").status_code == 404
                (tmp_path / direct).unlink()
                (tmp_path / direct).symlink_to(tmp_path / primary)
                assert client.get(path).status_code == 404
        finally:
            httpd.shutdown()
            thread.join(timeout=3)
