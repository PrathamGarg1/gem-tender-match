"""Full tender read: fake GeM documents, labelled rules, BoQ, scripted model, validation, cache."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fakes.documents import PdfPage, PdfSpec, build_pdf, build_xlsx, gem_bid_document_lines
from fakes.fake_gem import FakeDocument, FakeGemState
from fixtures_common import FAKE_BASE, fake_gem_overrides, make_gem_http
from support import HashingEmbedder, ScriptedModel
from support import test_settings as make_settings

from app.ai.bedrock import ModelError
from app.container import build_container
from app.db.database import iso, utcnow
from app.documents.reader import ReadError
from app.jobs.detail import load_detail
from app.jobs.states import ReadState
from app.ops.validation import gate_report

BID = "GEM/2026/B/7000001"
SPEC_LINES = [
    "Technical Specification: Reverse Osmosis Plant 500 LPH",
    "Installation and commissioning at site is mandatory",
    "Third party inspection may be carried out if required",
    "Consignee: Executive Engineer, Nagpur, Maharashtra 440001",
]


def good_reply(system: str, user: str) -> str:
    def line_of(text: str) -> int:
        for row in user.splitlines():
            if row.startswith("[") and text in row:
                return int(row[1 : row.index("]")])
        raise AssertionError(text)

    return json.dumps(
        {
            "items": [
                {
                    "name": "Reverse Osmosis Plant 500 LPH",
                    "quantity": None,
                    "unit": None,
                    "lines": [line_of("Reverse Osmosis Plant 500 LPH")],
                }
            ],
            "places": [
                {"city": "Nagpur", "state": "Maharashtra", "pincode": "440001", "lines": [line_of("Nagpur")]}
            ],
            "special": [
                {
                    "point": "Installation and commissioning at site is mandatory",
                    "severity": "rejection_risk",
                    "lines": [line_of("Installation and commissioning")],
                },
                {
                    "point": "Third party inspection may be carried out if required",
                    "severity": "important",
                    "lines": [line_of("Third party inspection")],
                },
                {
                    "point": "Warranty of 60 months",
                    "severity": "important",
                    "lines": [line_of("Installation")],
                },
            ],
        }
    )


def insert_tender(container: Any, revision: str = "rev1", bid: str = BID, b_id: str = "9000001") -> None:
    now = iso(utcnow())
    with container.db.write() as conn:
        conn.execute(
            "INSERT INTO tenders (bid_number, b_id, parent_b_id, title, category, quantity, end_at, is_open, "
            "listing_revision, catalog_version, first_seen_at, last_seen_at, updated_at) "
            "VALUES (?, ?, NULL, 'RO plant', 'Reverse Osmosis Plant', 2, '2030-01-15T09:30:00Z', 1, ?, 1, ?, ?, ?) "
            "ON CONFLICT(bid_number) DO UPDATE SET listing_revision = excluded.listing_revision",
            (bid, b_id, revision, now, now, now),
        )


def publish_documents(state: FakeGemState, b_id: str = "9000001") -> None:
    state.documents["/upload/boq.xlsx"] = FakeDocument(
        build_xlsx(
            {"BoQ": [["Item", "Quantity", "Unit"], ["RO membrane 8 inch", 4, "Nos"], ["UV lamp", 2, "Nos"]]}
        )
    )
    pdf = build_pdf(
        PdfSpec(
            pages=[
                PdfPage(lines=gem_bid_document_lines(BID, mse_relaxation="Yes | Partial")),
                PdfPage(lines=SPEC_LINES, links=[f"{FAKE_BASE}/upload/boq.xlsx"]),
            ]
        )
    )
    state.documents[f"/showbidDocument/{b_id}"] = FakeDocument(pdf, content_type="application/pdf")


@pytest.fixture
async def make(tmp_path: Path, gem_state: FakeGemState) -> AsyncIterator[Any]:
    built: list[Any] = []

    def factory(model: Any = None, **settings_overrides: Any) -> Any:
        settings = make_settings(tmp_path, **fake_gem_overrides(**settings_overrides))
        c = build_container(
            settings, embedder=HashingEmbedder(), gem=make_gem_http(settings, gem_state), model=model
        )
        c.db.migrate()
        built.append(c)
        return c

    yield factory
    for c in built:
        c.reader.close()
        await c.gem.aclose()
        c.db.close()


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ("is_open=0", "tender_closed"),
        ("end_at='2020-01-01T00:00:00Z'", "tender_closed"),
        ("listing_revision='rev2'", "listing_changed"),
    ],
)
async def test_stale_inputs_are_rechecked_before_paying_for_extraction(
    make: Any, gem_state: FakeGemState, change: str, error: str
) -> None:
    model = ScriptedModel(good_reply)
    c = make(model)
    insert_tender(c)
    publish_documents(gem_state)

    async def update_listing(bid: str, state: ReadState) -> None:
        if state == ReadState.MODEL_READ:
            with c.db.write() as conn:
                conn.execute(f"UPDATE tenders SET {change} WHERE bid_number=?", (bid,))

    c.reads.on_state = update_listing
    with pytest.raises(ReadError, match=error):
        await c.reads.read(BID)
    assert not model.calls
    with c.db.read() as conn:
        assert conn.execute("SELECT error_code FROM tender_reads").fetchone()[0] == error
    if error == "tender_closed":
        with pytest.raises(ReadError, match="tender_closed"):
            await c.reads.read(BID)
        assert not model.calls


async def test_full_read_ready_with_rules_boq_model_and_evidence(make: Any, gem_state: FakeGemState) -> None:
    model = ScriptedModel(good_reply)
    c = make(model)
    insert_tender(c)
    publish_documents(gem_state)
    seen: list[ReadState] = []

    async def on_state(bid: str, state: ReadState) -> None:
        seen.append(state)

    c.reads.on_state = on_state
    assert await c.reads.read(BID) == ReadState.READY
    for state in (
        ReadState.FETCH_MAIN_PDF,
        ReadState.PARSE_LABELLED_RULES,
        ReadState.MODEL_READ,
        ReadState.VALIDATE_EVIDENCE,
        ReadState.SAVE_RESULT,
        ReadState.READY,
    ):
        assert state in seen

    detail = load_detail(c, BID)
    assert detail is not None and detail.read_status.value == "ready"
    rules = {r.key: r for r in detail.requirements}
    assert rules["emd_amount"].normalized == 50000
    assert rules["mse_relaxation"].normalized == "partial"
    assert [i.name for i in detail.items] == ["Reverse Osmosis Plant 500 LPH"]
    assert [(b.name, b.quantity, b.unit) for b in detail.boq_rows] == [
        ("RO membrane 8 inch", 4.0, "Nos"),
        ("UV lamp", 2.0, "Nos"),
    ]
    assert detail.places[0].pincode == "440001"
    # The invented "60 months" warranty was dropped by the validator.
    assert [s.point for s in detail.special] == [
        "Installation and commissioning at site is mandatory",
        "Third party inspection may be carried out if required",
    ]
    cited = {e for r in detail.requirements for e in r.evidence_ids}
    cited |= {e for s in detail.special for e in s.evidence_ids}
    cited |= {e for b in detail.boq_rows for e in b.evidence_ids}
    assert cited <= {e.evidence_id for e in detail.evidence}
    boq_ref = next(e for e in detail.evidence if e.evidence_id == detail.boq_rows[0].evidence_ids[0])
    assert boq_ref.sheet == "BoQ" and boq_ref.row == 2 and boq_ref.file_type == "xlsx"
    assert not detail.flags.model_incomplete and not detail.flags.stale
    assert [a.role for a in detail.attachments] == ["main", "attachment"]
    with sqlite3.connect(c.settings.database_path) as conn:
        report = gate_report(conn, [BID])
    assert report["ai"]["unsupported_claims_dropped"] == 1
    assert report["attachments"]["read"] == report["attachments"]["expected"] == 1

    with c.db.read() as conn:
        usage = conn.execute("SELECT * FROM ai_usage_daily").fetchone()
        read = conn.execute("SELECT * FROM tender_reads").fetchone()
    assert (usage["input_tokens"], usage["output_tokens"], usage["calls"]) == (1000, 200, 1)
    assert read["ai_pending_json"] is None and read["model_version"] == "extract-v1"

    # Cached: a second read makes no GeM or model calls.
    requests = len(gem_state.request_log)
    assert await c.reads.read(BID) == ReadState.READY
    assert len(model.calls) == 1 and len(gem_state.request_log) == requests


async def test_revision_change_keeps_previous_result_visible_until_replaced(
    make: Any, gem_state: FakeGemState
) -> None:
    model = ScriptedModel(good_reply)
    c = make(model)
    insert_tender(c, "rev1")
    publish_documents(gem_state)
    await c.reads.read(BID)

    insert_tender(c, "rev2")
    detail = load_detail(c, BID)
    assert detail.flags.stale and detail.items
    assert not c.reads.is_fresh(BID)

    # The replacement fails with a retryable error: the old result stays visible as stale.
    del gem_state.documents["/showbidDocument/9000001"]
    with pytest.raises(ReadError) as info:
        await c.reads.read(BID)
    assert info.value.retryable
    detail = load_detail(c, BID)
    assert detail.flags.stale and detail.items and detail.requirements

    publish_documents(gem_state)
    assert await c.reads.read(BID) == ReadState.READY
    detail = load_detail(c, BID)
    assert not detail.flags.stale
    with c.db.read() as conn:
        row = conn.execute("SELECT listing_revision, previous_result_json FROM tender_reads").fetchone()
    assert row["listing_revision"] == "rev2" and row["previous_result_json"] is None


async def test_permanent_failure_keeps_previous_result(make: Any, gem_state: FakeGemState) -> None:
    c = make(ScriptedModel(good_reply))
    insert_tender(c, "rev1")
    publish_documents(gem_state)
    await c.reads.read(BID)
    insert_tender(c, "rev2")
    c.settings.gem_max_file_bytes = 1000
    with pytest.raises(ReadError) as info:
        await c.reads.read(BID)
    assert not info.value.retryable
    detail = load_detail(c, BID)
    assert detail.read_status.value == "failed"
    assert detail.flags.stale and detail.items


async def test_model_output_is_reused_after_crash_before_save(make: Any, gem_state: FakeGemState) -> None:
    model = ScriptedModel(good_reply)
    c = make(model)
    insert_tender(c)
    publish_documents(gem_state)
    original = c.reads._set_state

    async def crash_on_validate(bid: str, state: ReadState) -> None:
        if state == ReadState.VALIDATE_EVIDENCE:
            raise RuntimeError("worker killed")
        await original(bid, state)

    c.reads._set_state = crash_on_validate
    with pytest.raises(RuntimeError):
        await c.reads.read(BID)
    with c.db.read() as conn:
        assert conn.execute("SELECT ai_pending_json FROM tender_reads").fetchone()[0] is not None
    c.reads._set_state = original
    assert await c.reads.read(BID, force=True) == ReadState.READY
    assert len(model.calls) == 1
    with c.db.read() as conn:
        assert conn.execute("SELECT calls FROM ai_usage_daily").fetchone()[0] == 1


async def test_model_unavailable_paths(make: Any, gem_state: FakeGemState) -> None:
    publish_documents(gem_state)

    c = make(None, ai_provider="disabled")
    insert_tender(c)
    assert await c.reads.read(BID) == ReadState.MODEL_INCOMPLETE
    detail = load_detail(c, BID)
    assert detail.flags.model_incomplete and detail.requirements and detail.boq_rows and not detail.items

    rejected = ScriptedModel(ModelError("AccessDeniedException", retryable=False))
    c.model = rejected
    assert await c.reads.read(BID, force=True) == ReadState.MODEL_INCOMPLETE
    with c.db.read() as conn:
        assert (
            conn.execute("SELECT error_code FROM tender_reads").fetchone()[0] == "model_AccessDeniedException"
        )

    c.model = ScriptedModel(ModelError("ThrottlingException", retryable=True))
    with pytest.raises(ReadError) as info:
        await c.reads.read(BID, force=True)
    assert info.value.retryable and info.value.code == "model_ThrottlingException"

    c.model = ScriptedModel("garbage", "more garbage")
    assert await c.reads.read(BID, force=True) == ReadState.MODEL_INCOMPLETE
    assert len(c.model.calls) == 2


async def test_daily_budget_blocks_model_call(make: Any, gem_state: FakeGemState) -> None:
    model = ScriptedModel(good_reply)
    c = make(model, bedrock_daily_input_token_limit=500)
    insert_tender(c)
    publish_documents(gem_state)
    from app.jobs.reads import usage_day

    with c.db.write() as conn:
        conn.execute(
            "INSERT INTO ai_usage_daily (day, input_tokens, output_tokens, calls) VALUES (?, 500, 0, 1)",
            (usage_day(),),
        )
    assert c.reads.budget_exhausted()
    assert await c.reads.read(BID) == ReadState.MODEL_INCOMPLETE
    assert model.calls == []


async def test_unchanged_documents_reuse_ai_beyond_freshness_window(
    make: Any, gem_state: FakeGemState
) -> None:
    model = ScriptedModel(good_reply, good_reply)
    c = make(model)
    insert_tender(c)
    publish_documents(gem_state)
    assert await c.reads.read(BID) == ReadState.READY
    original = load_detail(c, BID)
    assert original.special and original.places
    requests = len(gem_state.request_log)

    def expire() -> None:
        with c.db.write() as conn:
            conn.execute("UPDATE tender_reads SET checked_at = '2020-01-01T00:00:00Z'")
            conn.execute("UPDATE tender_files SET checked_at = '2020-01-01T00:00:00Z'")

    expire()
    c.reads.mark_queued(BID, "rev1")
    assert await c.reads.read(BID) == ReadState.READY
    assert len(gem_state.request_log) > requests
    assert len(model.calls) == 1
    refreshed = load_detail(c, BID)
    assert refreshed.special == original.special and refreshed.places == original.places
    assert refreshed.evidence == original.evidence
    with c.db.read() as conn:
        assert conn.execute("SELECT calls FROM ai_usage_daily").fetchone()[0] == 1

    expire()
    gem_state.documents["/upload/boq.xlsx"] = FakeDocument(
        build_xlsx({"BoQ": [["Item", "Quantity", "Unit"], ["New membrane", 19, "Nos"]]})
    )
    assert await c.reads.read(BID) == ReadState.READY
    assert len(model.calls) == 2
    assert load_detail(c, BID).boq_rows[0].name == "New membrane"


async def test_does_not_exceed_the_daily_allowance_on_json_repair(make: Any, gem_state: FakeGemState) -> None:
    model = ScriptedModel("malformed", good_reply)
    c = make(model, bedrock_daily_output_token_limit=2048)
    insert_tender(c)
    publish_documents(gem_state)
    assert await c.reads.read(BID) == ReadState.MODEL_INCOMPLETE
    assert len(model.calls) == 1
    assert c.reads.reserved_input == c.reads.reserved_output == 0
    with c.db.read() as conn:
        assert tuple(
            conn.execute("SELECT calls,input_tokens,output_tokens FROM ai_usage_daily").fetchone()
        ) == (1, 1000, 200)


async def test_zero_model_limit_blocks_the_first_call(make: Any) -> None:
    c = make(ScriptedModel(good_reply), bedrock_daily_input_token_limit=0)
    assert c.reads.budget_exhausted()


async def test_concurrent_reads_reserve_the_remaining_budget(make: Any) -> None:
    import asyncio

    from app.ai.bedrock import ModelError
    from app.jobs.reads import MeteredModel

    entered = asyncio.Event()
    release = asyncio.Event()

    class GatedModel(ScriptedModel):
        async def converse(self, system: str, user: str, *, max_tokens: int) -> Any:
            entered.set()
            await release.wait()
            return await super().converse(system, user, max_tokens=max_tokens)

    model = GatedModel("{}")
    c = make(model, bedrock_daily_output_token_limit=2048)
    metered = MeteredModel(c.reads, model)
    pending = asyncio.create_task(metered.converse("system", "test", max_tokens=2048))
    await asyncio.wait_for(entered.wait(), timeout=3)
    try:
        with pytest.raises(ModelError, match="ai_daily_budget_exhausted"):
            await metered.converse("system", "second", max_tokens=2048)
    finally:
        release.set()
        await pending
    assert len(model.calls) == 1
    assert c.reads.reserved_input == c.reads.reserved_output == 0
