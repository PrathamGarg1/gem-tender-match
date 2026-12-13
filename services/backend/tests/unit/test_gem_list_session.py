from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fakes.fake_gem import FakeDocument, FakeGemState, make_doc
from fixtures_common import fake_gem_overrides, make_gem_http
from support import test_settings as make_settings

from app.gem.client import LIST_SESSION_MAX_AGE_S, GemListClient
from app.gem.http import FetchError, GemHttp


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def state() -> FakeGemState:
    s = FakeGemState()
    for n in range(25):
        s.docs.append(make_doc(n, f"Tender {n}", "Water Purification Plant"))
    return s


@pytest.fixture
async def http(tmp_path: Path, state: FakeGemState) -> AsyncIterator[GemHttp]:
    client = make_gem_http(make_settings(tmp_path, **fake_gem_overrides()), state)
    yield client
    await client.aclose()


def paths(state: FakeGemState) -> list[str]:
    return [path for _, path in state.request_log]


async def test_json_labelled_text_html_is_accepted_with_session_token(
    http: GemHttp, state: FakeGemState
) -> None:
    assert state.list_content_type.startswith("text/html")
    page = await GemListClient(http).page(1)
    assert page.num_found == 25 and len(page.docs) == 10
    assert paths(state) == ["/all-bids", "/all-bids-data"]
    assert state.header_violations == 0
    assert http.list_session is not None
    assert http.list_session.token == state.issued_tokens[0]


async def test_application_json_still_accepted(http: GemHttp, state: FakeGemState) -> None:
    state.list_content_type = "application/json"
    assert (await GemListClient(http).page(1)).num_found == 25


async def test_session_is_shared_and_refreshed_when_old(http: GemHttp, state: FakeGemState) -> None:
    clock = Clock()
    await GemListClient(http, clock=clock).page(1)
    await GemListClient(http, clock=clock).page(2)
    assert paths(state).count("/all-bids") == 1
    clock.now += LIST_SESSION_MAX_AGE_S + 1
    await GemListClient(http, clock=clock).page(3)
    assert paths(state).count("/all-bids") == 2
    assert http.list_session is not None and http.list_session.token == state.issued_tokens[1]


async def test_rejected_session_is_refreshed_once(http: GemHttp, state: FakeGemState) -> None:
    client = GemListClient(http)
    await client.page(1)
    state.revoke_tokens()
    page = await client.page(2)
    assert page.start == 10
    assert paths(state) == ["/all-bids", "/all-bids-data", "/all-bids-data", "/all-bids", "/all-bids-data"]
    assert state.header_violations == 1


async def test_second_rejection_fails_without_looping(http: GemHttp, state: FakeGemState) -> None:
    state.session_page_has_token = False
    state.session_sets_cookie = False
    with pytest.raises(FetchError) as info:
        await GemListClient(http).page(1)
    assert info.value.code == "http_403"
    assert paths(state) == ["/all-bids", "/all-bids-data", "/all-bids", "/all-bids-data"]


async def test_token_falls_back_to_the_csrf_cookie(http: GemHttp, state: FakeGemState) -> None:
    state.session_page_has_token = False
    assert (await GemListClient(http).page(1)).num_found == 25
    assert state.header_violations == 0


async def test_token_falls_back_to_the_placeholder(http: GemHttp, state: FakeGemState) -> None:
    state.session_page_has_token = False
    state.session_sets_cookie = False
    state.accept_dummy_csrf = True
    assert (await GemListClient(http).page(1)).num_found == 25
    assert http.list_session is not None and http.list_session.token == "dummy"


async def test_session_page_bot_markers_do_not_open_the_circuit(http: GemHttp, state: FakeGemState) -> None:
    # The fake page, like GeM's, says "Please enable JavaScript" and loads a bot-defense script.
    await GemListClient(http).page(1)
    await GemListClient(http).page(2)
    assert paths(state).count("/all-bids-data") == 2


async def test_bot_page_on_the_list_request_still_opens_the_circuit(
    http: GemHttp, state: FakeGemState
) -> None:
    state.bot_mode = True
    with pytest.raises(FetchError) as info:
        await GemListClient(http).page(1)
    assert info.value.code == "bot_page"
    with pytest.raises(FetchError) as again:
        await GemListClient(http).page(1)
    assert again.value.code == "circuit_open"
    assert paths(state) == ["/all-bids", "/all-bids-data"]


async def test_expect_json_still_rejects_html(http: GemHttp, state: FakeGemState) -> None:
    base = http.settings.gem_bidplus_base_url
    state.documents["/html"] = FakeDocument(b"<html><body>Maintenance</body></html>", "text/html")
    state.documents["/json"] = FakeDocument(b'{"bbt_title":["Security check unit"]}', "text/html")
    with pytest.raises(FetchError) as info:
        await http.fetch(f"{base}/html", expect_json=True)
    assert info.value.code == "html_response"
    assert (await http.fetch(f"{base}/json", expect_json=True)).body.startswith(b"{")


async def test_page_checks_off_requires_allow_html(http: GemHttp) -> None:
    with pytest.raises(ValueError):
        await http.fetch(f"{http.settings.gem_bidplus_base_url}/x", page_checks=False)
