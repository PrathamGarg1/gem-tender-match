from __future__ import annotations

import io
import zipfile

import httpx
import pytest
from fakes.documents import PdfPage, PdfSpec, build_csv, build_docx, build_pdf, build_xlsx
from support import test_settings as make_settings

from app.documents.detect import UnsafeArchiveError, ZipLimits, check_zip, detect_type
from app.documents.links import discover, raw_uri_links
from app.documents.urls import UnsafeUrlError, UrlPolicy, is_skipped
from app.gem.http import FetchError, GemHttp, is_bot_page, is_login_page, looks_like_html, looks_like_json

PUBLIC = UrlPolicy(resolver=lambda host: ["164.100.1.1"])


@pytest.mark.parametrize(
    "url",
    [
        "https://bidplus.gem.gov.in/upload_nas/abc.pdf",
        "https://fulfilment.gem.gov.in/contract/slafds?x=1",
        "https://mkp.gem.gov.in/SpecificationDocument/123",
        "https://assets-bg.gem.gov.in/file.pdf",
        "https://admin.gem.gov.in/doc",
        "https://gem.gov.in/doc",
        "https://newhost.gem.gov.in/doc",
    ],
)
def test_approved_urls(url: str) -> None:
    assert PUBLIC.validate(url) == url


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("http://bidplus.gem.gov.in/x", "url_scheme"),
        ("ftp://bidplus.gem.gov.in/x", "url_scheme"),
        ("javascript:alert(1)", "url_no_host"),
        ("https://user:pass@bidplus.gem.gov.in/x", "url_userinfo"),
        ("https://bidplus.gem.gov.in@evil.com/x", "url_userinfo"),
        ("https://127.0.0.1/x", "url_ip_literal"),
        ("https://[::1]/x", "url_ip_literal"),
        ("https://169.254.169.254/latest/meta-data", "url_ip_literal"),
        ("https://localhost/x", "url_localhost"),
        ("https://evil.com/x", "url_host_not_approved"),
        ("https://gem.gov.in.evil.com/x", "url_host_not_approved"),
        ("https://bidplus.gem.gov.in:8443/x", "url_port"),
    ],
)
def test_rejected_urls(url: str, code: str) -> None:
    with pytest.raises(UnsafeUrlError) as info:
        PUBLIC.validate(url)
    assert info.value.code == code


def test_private_dns_destination_rejected() -> None:
    policy = UrlPolicy(resolver=lambda host: ["10.0.0.5"])
    with pytest.raises(UnsafeUrlError) as info:
        policy.validate("https://internal.gem.gov.in/x")
    assert info.value.code == "url_private_destination"


def test_skip_rules() -> None:
    for url in (
        "https://bidplus.gem.gov.in/gtc/pdfByDate/1",
        "https://bidplus.gem.gov.in/x/downloadOmppdfile/2",
        "https://mkp.gem.gov.in/showCatalogue/3",
        "https://fulfilment.gem.gov.in/bidsla/4",
    ):
        assert is_skipped(url)
    assert not is_skipped("https://fulfilment.gem.gov.in/contract/slafds/5")


def test_link_discovery_every_page_dedupe_and_filters() -> None:
    pdf = build_pdf(
        PdfSpec(
            pages=[
                PdfPage(lines=["page one"], links=["https://bidplus.gem.gov.in/upload_nas/a.pdf"]),
                PdfPage(
                    lines=["page two"],
                    links=[
                        "https://mkp.gem.gov.in/BoqDocument/9",
                        "https://bidplus.gem.gov.in/upload_nas/a.pdf",
                        "https://bidplus.gem.gov.in/gtc/pdfByDate/1",
                    ],
                ),
                PdfPage(
                    lines=["page three"], links=["https://evil.example.com/x", "http://bidplus.gem.gov.in/y"]
                ),
                PdfPage(lines=["page four"], links=["https://fulfilment.gem.gov.in/contract/slafds/1"]),
            ]
        )
    )
    assert len(raw_uri_links(pdf)) == 7
    result = discover(pdf, PUBLIC)
    assert [(c.url, c.page) for c in result.candidates] == [
        ("https://bidplus.gem.gov.in/upload_nas/a.pdf", 1),
        ("https://mkp.gem.gov.in/BoqDocument/9", 2),
        ("https://fulfilment.gem.gov.in/contract/slafds/1", 4),
    ]
    assert result.duplicates == 1
    assert len(result.skipped_standard) == 1
    assert sorted(code for _, code in result.rejected) == ["url_host_not_approved", "url_scheme"]


LIMITS = ZipLimits()


def test_magic_byte_detection_ignores_names_and_types() -> None:
    assert detect_type(build_pdf(PdfSpec(pages=[PdfPage(lines=["x"])])), LIMITS) == "pdf"
    assert detect_type(build_docx(["hello"]), LIMITS) == "docx"
    assert detect_type(build_xlsx({"S": [["a", "b"], [1, 2]]}), LIMITS) == "xlsx"
    assert detect_type(build_csv([["a", "b"], ["1", "2"]]), LIMITS) == "csv"
    assert detect_type(build_csv([["a", "b"], ["1", "2"]], delimiter="\t"), LIMITS) == "tsv"
    assert detect_type(b"<!DOCTYPE html><html><body>x</body></html>", LIMITS) == "html"
    assert detect_type(b"\x89PNG\r\n\x1a\n\x00\x00binary", LIMITS) == "unsupported"
    assert detect_type(b"", LIMITS) == "empty"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("readme.txt", "hi")
    assert detect_type(buffer.getvalue(), LIMITS) == "unsupported"


def test_zip_bomb_and_traversal_rejected() -> None:
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"0" * 5_000_000)
    with pytest.raises(UnsafeArchiveError) as info:
        check_zip(bomb.getvalue(), LIMITS)
    assert info.value.code == "zip_ratio_exceeded"
    assert detect_type(bomb.getvalue(), LIMITS) == "zip_unsafe"

    traversal = io.BytesIO()
    with zipfile.ZipFile(traversal, "w") as z:
        z.writestr("../../etc/passwd", "x")
    with pytest.raises(UnsafeArchiveError) as info:
        check_zip(traversal.getvalue(), LIMITS)
    assert info.value.code == "zip_path_traversal"

    big = io.BytesIO()
    with zipfile.ZipFile(big, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("xl/workbook.xml", b"x" * 2000)
    with pytest.raises(UnsafeArchiveError):
        check_zip(big.getvalue(), ZipLimits(max_uncompressed=1000))


def test_bot_page_detection() -> None:
    assert is_bot_page("text/html", b"<html><body>Please solve the CAPTCHA</body></html>")
    assert is_bot_page("text/html; charset=utf-8", b"<html><title>Access Denied</title></html>")
    assert not is_bot_page("application/pdf", b"%PDF-1.7 captcha-free")
    assert not is_bot_page("text/html", b"<html><body>Bid document not available</body></html>")


def test_json_labelled_html_is_not_html_or_a_bot_page() -> None:
    # GeM's list endpoint sends JSON as text/html; a tender title can contain a bot marker.
    assert not looks_like_html("text/html; charset=UTF-8", b'{"code":200}')
    assert not is_bot_page("text/html", b'{"bbt_title":["Security check equipment"]}')
    assert not is_bot_page("text/html", b'{"bbt_title":["CAPTCHA printer"]}')
    assert not is_login_page("text/html", b'{"t":"<form> login password"}')
    assert looks_like_html("text/html", b"<html><body>{}</body></html>")
    assert looks_like_html("text/html", b"Service unavailable")


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b'{"a": 1}', True),
        (b"  \r\n[1, 2]", True),
        (b'\xef\xbb\xbf {"a": 1}', True),
        (b'{"a": 1', False),
        (b"<html>{}</html>", False),
        (b"1", False),
        (b'"text"', False),
        (b"", False),
        (b"\xff\xfe{", False),
    ],
)
def test_looks_like_json(body: bytes, expected: bool) -> None:
    assert looks_like_json(body) is expected


def _http(tmp_path, handler) -> GemHttp:  # type: ignore[no-untyped-def]
    settings = make_settings(tmp_path, gem_bidplus_rps=1000.0, gem_host_rps=1000.0, gem_max_file_bytes=1000)
    return GemHttp(
        settings,
        transport=httpx.MockTransport(handler),
        policy=UrlPolicy(resolver=lambda host: ["164.100.1.1"]),
        inline_retry_delays=(0.0,),
    )


async def test_redirects_are_revalidated(tmp_path) -> None:  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/a":
            return httpx.Response(302, headers={"Location": "https://mkp.gem.gov.in/b"})
        if request.url.path == "/b":
            return httpx.Response(302, headers={"Location": "https://169.254.169.254/latest"})
        return httpx.Response(200, content=b"%PDF-1.4 ok")

    http = _http(tmp_path, handler)
    with pytest.raises(FetchError) as info:
        await http.fetch("https://bidplus.gem.gov.in/a")
    assert info.value.code == "redirect_url_ip_literal"
    await http.aclose()


async def test_redirect_limit_and_success_chain(tmp_path) -> None:  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        n = int(request.url.path.strip("/") or 0)
        if n < 7:
            return httpx.Response(302, headers={"Location": f"/{n + 1}"})
        return httpx.Response(200, content=b"%PDF-1.4 ok")

    http = _http(tmp_path, handler)
    with pytest.raises(FetchError) as info:
        await http.fetch("https://bidplus.gem.gov.in/0")
    assert info.value.code == "too_many_redirects"
    ok = await http.fetch("https://bidplus.gem.gov.in/3")
    assert ok.redirects[-1].endswith("/7")
    await http.aclose()


async def test_byte_limit_empty_and_html_and_bot(tmp_path) -> None:  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        return {
            "/big": httpx.Response(200, content=b"x" * 5000),
            "/empty": httpx.Response(200, content=b""),
            "/html": httpx.Response(
                200, content=b"<html>nothing</html>", headers={"Content-Type": "text/html"}
            ),
            "/bot": httpx.Response(200, content=b"<html>Access Denied captcha</html>"),
            "/login": httpx.Response(
                200,
                content=b"<html><form>Login password</form></html>",
                headers={"Content-Type": "text/html"},
            ),
            "/flaky": httpx.Response(503),
        }[request.url.path]

    http = _http(tmp_path, handler)
    for path, code in [
        ("/big", "file_too_large"),
        ("/empty", "empty_response"),
        ("/html", "html_response"),
        ("/login", "login_page"),
        ("/flaky", "http_503"),
    ]:
        with pytest.raises(FetchError) as info:
            await http.fetch(f"https://mkp.gem.gov.in{path}")
        assert info.value.code == code, path
    with pytest.raises(FetchError) as info:
        await http.fetch("https://fulfilment.gem.gov.in/bot")
    assert info.value.code == "bot_page"
    # Circuit open for fulfilment only.
    with pytest.raises(FetchError) as info:
        await http.fetch("https://fulfilment.gem.gov.in/big")
    assert info.value.code == "circuit_open"
    with pytest.raises(FetchError) as info:
        await http.fetch("https://mkp.gem.gov.in/big")
    assert info.value.code == "file_too_large"
    await http.aclose()
