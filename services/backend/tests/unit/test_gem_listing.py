from __future__ import annotations

import json

import pytest

from app.config.settings import DEFAULT_GEM_USER_AGENT
from app.gem.listing import (
    SchemaDriftError,
    extract_list_csrf,
    list_form,
    list_headers,
    list_payload,
    normalize_row,
    parse_end_at,
    parse_list_response,
)


def test_full_walk_payload_is_exact() -> None:
    assert list_payload(1) == {
        "page": 1,
        "param": {"searchBid": "", "searchType": "fullText"},
        "filter": {
            "bidStatusType": "ongoing_bids",
            "byType": "all",
            "highBidValue": "",
            "byEndDate": {"from": "", "to": ""},
            "sort": "Bid-End-Date-Oldest",
        },
    }


def test_newest_first_and_bid_lookup_payloads() -> None:
    assert list_payload(3, "Bid-Start-Date-Latest")["filter"]["sort"] == "Bid-Start-Date-Latest"
    lookup = list_payload(1, search_bid="GEM/2026/B/123")
    assert lookup["param"] == {"searchBid": "GEM/2026/B/123", "searchType": "fullText"}
    assert lookup["page"] == 1
    with pytest.raises(ValueError):
        list_payload(0)


def test_form_fields_are_compact_json_and_session_csrf() -> None:
    form = list_form(list_payload(2), "0123456789abcdef0123456789abcdef")
    assert set(form) == {"payload", "csrf_bd_gem_nk"}
    assert form["csrf_bd_gem_nk"] == "0123456789abcdef0123456789abcdef"
    assert " " not in form["payload"]
    assert json.loads(form["payload"])["page"] == 2


def test_required_headers_are_exact() -> None:
    headers = list_headers("https://bidplus.gem.gov.in", DEFAULT_GEM_USER_AGENT)
    assert headers == {
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Origin": "https://bidplus.gem.gov.in",
        "Referer": "https://bidplus.gem.gov.in/all-bids",
        "X-Requested-With": "XMLHttpRequest",
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36"
        ),
    }


def test_extracts_csrf_token_from_load_bids() -> None:
    token = "9f86d081884c7d659a2feaa0c55ad015"
    page = (
        "<script>function loadBids(page) { $.ajax({ url: 'https://bidplus.gem.gov.in/all-bids-data',"
        " type: 'POST', dataType: 'json',\n data: {'payload': JSON.stringify({page: page}),"
        f" 'csrf_bd_gem_nk': '{token}'}}}}); }}</script>"
    )
    assert extract_list_csrf(page) == token
    assert extract_list_csrf(page.replace("'", '"')) == token


def test_csrf_token_must_follow_the_list_call() -> None:
    assert extract_list_csrf("<input name='csrf_bd_gem_nk' value='9f86d081884c7d659a2feaa0c55ad015'>") is None
    assert extract_list_csrf("'all-bids-data' 'csrf_bd_gem_nk': 'not-a-token'") is None
    assert extract_list_csrf("") is None


def test_parse_response_paths() -> None:
    page = parse_list_response(
        {"response": {"response": {"numFound": 48504, "start": 0, "docs": [{"a": 1}] * 10}}}
    )
    assert page.num_found == 48504
    assert page.start == 0
    assert len(page.docs) == 10


@pytest.mark.parametrize(
    "body",
    [{}, {"response": {}}, {"response": {"response": {"docs": "x", "numFound": 1}}}, None, []],
)
def test_schema_drift_is_reported(body: object) -> None:
    with pytest.raises(SchemaDriftError):
        parse_list_response(body)


SCALAR = {
    "b_bid_number": "GEM\\/2026\\/B\\/7000001",
    "bbt_title": "  Reverse   Osmosis Plant ",
    "b_category_name": "Water Treatment",
    "id": "9123",
    "b_id_parent": "9000",
    "b_total_quantity": "2",
    "ba_official_details_minName": "Ministry Of Jal Shakti",
    "ba_official_details_deptName": "Water Resources",
    "final_end_date_sort": "2026-12-22T09:30:00Z",
    "b_type": "0",
    "b_is_custom_item": "1",
    "is_high_value": False,
    "unexpected_field": {"deep": [1, 2]},
}


def test_scalar_and_one_element_array_normalize_identically() -> None:
    arrays = {k: [v] for k, v in SCALAR.items()}
    a = normalize_row(SCALAR)
    b = normalize_row(arrays)
    assert a == b
    assert a is not None
    assert a.bid_number == "GEM/2026/B/7000001"
    assert a.title == "Reverse Osmosis Plant"
    assert a.category == "Water Treatment"
    assert a.b_id == "9123"
    assert a.parent_b_id == "9000"
    assert a.quantity == 2
    assert a.end_at == "2026-12-22T09:30:00Z"
    assert a.goods is True
    assert a.custom_item is True
    assert a.high_value is False


def test_title_and_b_id_fallbacks() -> None:
    row = normalize_row({"b_bid_number": "GEM/2026/B/1", "bd_category_name": "Pumps", "b_id": "77"})
    assert row is not None
    assert row.title == "Pumps"
    assert row.category == "Pumps"
    assert row.b_id == "77"
    assert row.goods is None


def test_missing_bid_number_is_skipped() -> None:
    assert normalize_row({"bbt_title": "x"}) is None
    assert normalize_row({"b_bid_number": []}) is None


def test_listing_revision_changes_with_listing_fields_only() -> None:
    a = normalize_row(SCALAR)
    b = normalize_row({**SCALAR, "ba_official_details_minName": "Other"})
    c = normalize_row({**SCALAR, "final_end_date_sort": "2026-12-23T09:30:00Z"})
    assert a and b and c
    assert a.listing_revision == b.listing_revision
    assert a.listing_revision != c.listing_revision


def test_end_date_parsing() -> None:
    assert parse_end_at("2026-12-22T15:00:00") == "2026-12-22T09:30:00Z"  # naive treated as IST
    assert parse_end_at("22-12-2026 15:00:00") == "2026-12-22T09:30:00Z"
    assert parse_end_at("2026-12-22T15:00:00Z", z_is_ist_wallclock=True) == "2026-12-22T09:30:00Z"
    assert parse_end_at("garbage") is None
