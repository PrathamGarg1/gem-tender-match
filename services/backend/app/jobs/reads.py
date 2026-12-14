"""One durable tender read: documents, labelled rules, BoQ, model extraction, validation, save.

A usable previous result is never erased before its replacement succeeds; it
is kept in previous_result_json and shown as stale. The model output is stored
in ai_pending_json right after the call so a crash before SAVE_RESULT does not
pay for a second model call.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta, timezone
from typing import TYPE_CHECKING, Any

from app.ai.bedrock import ModelClient, ModelError, ModelResponse
from app.ai.boq import parse_boq, quantity_conflict
from app.ai.evidence import budget_evidence, build_evidence
from app.ai.extraction import SYSTEM_PROMPT, EvidenceValidator, ModelRun, run_extraction, user_prompt
from app.db.database import iso, parse_iso, utcnow
from app.documents.reader import ReadError, TenderRef
from app.jobs.detail import read_result
from app.jobs.states import RANKABLE_STATES, ReadState
from app.rules.labels import extract_rules

if TYPE_CHECKING:
    from app.container import Container

log = logging.getLogger(__name__)

PROMPT_VERSION = "extract-v1"
IST = timezone(timedelta(hours=5, minutes=30))
StateCallback = Callable[[str, ReadState], Awaitable[None]]


def usage_day() -> str:
    return utcnow().astimezone(IST).date().isoformat()


class MeteredModel:
    """Account for each response, including a failed first attempt before JSON repair.

    All model invocations share the application's single worker event loop. Reserve
    headroom before awaiting the SDK, so simultaneous reads cannot each spend the
    same remaining allowance. Only aggregate provider token counts go to SQLite.
    """

    def __init__(self, owner: TenderReadService, model: ModelClient) -> None:
        self.owner = owner
        self.model = model
        self.model_id = model.model_id

    async def converse(self, system: str, user: str, *, max_tokens: int) -> ModelResponse:
        # UTF-8 bytes plus space for the chat template are a conservative estimate.
        reserved = len(system.encode()) + len(user.encode()) + 512
        if self.owner.budget_exhausted(reserved, max_tokens):
            raise ModelError("ai_daily_budget_exhausted", retryable=False)
        self.owner.reserved_input += reserved
        self.owner.reserved_output += max_tokens
        try:
            response = await self.model.converse(system, user, max_tokens=max_tokens)
            self.owner.record_usage(response)
            return response
        finally:
            self.owner.reserved_input -= reserved
            self.owner.reserved_output -= max_tokens


class TenderReadService:
    def __init__(self, container: Container, on_state: StateCallback | None = None) -> None:
        self.c = container
        self.on_state = on_state
        self.reserved_input = 0
        self.reserved_output = 0

    # Budget -------------------------------------------------------------------

    def budget_exhausted(self, requested_input: int = 1, requested_output: int = 1) -> bool:
        s = self.c.settings
        with self.c.db.read() as conn:
            row = conn.execute(
                "SELECT input_tokens, output_tokens FROM ai_usage_daily WHERE day = ?", (usage_day(),)
            ).fetchone()
        return bool(
            (row["input_tokens"] if row else 0) + self.reserved_input + requested_input
            > s.bedrock_daily_input_token_limit
            or (row["output_tokens"] if row else 0) + self.reserved_output + requested_output
            > s.bedrock_daily_output_token_limit
        )

    def record_usage(self, response: ModelResponse) -> None:
        with self.c.db.write() as conn:
            conn.execute(
                "INSERT INTO ai_usage_daily (day, input_tokens, output_tokens, calls) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(day) DO UPDATE SET input_tokens = input_tokens + excluded.input_tokens, "
                "output_tokens = output_tokens + excluded.output_tokens, calls = calls + excluded.calls",
                (usage_day(), response.input_tokens, response.output_tokens, 1),
            )

    # State --------------------------------------------------------------------

    async def _set_state(self, bid: str, state: ReadState) -> None:
        with self.c.db.write() as conn:
            conn.execute(
                "UPDATE tender_reads SET state = ?, updated_at = ? WHERE bid_number = ?",
                (state.value, iso(utcnow()), bid),
            )
        if self.on_state is not None:
            await self.on_state(bid, state)

    def is_fresh(self, bid: str) -> bool:
        """A usable result for the current listing revision checked within the reuse window."""
        with self.c.db.read() as conn:
            row = conn.execute(
                "SELECT r.state, r.listing_revision, r.checked_at, r.model_version, t.listing_revision AS current "
                "FROM tender_reads r JOIN tenders t ON t.bid_number = r.bid_number WHERE r.bid_number = ?",
                (bid,),
            ).fetchone()
        if row is None or row["state"] not in RANKABLE_STATES or row["listing_revision"] != row["current"]:
            return False
        if row["model_version"] not in (None, PROMPT_VERSION) or not row["checked_at"]:
            return False
        age = utcnow() - parse_iso(row["checked_at"])
        return age <= timedelta(hours=self.c.settings.deep_read_max_age_hours)

    def mark_queued(self, bid: str, revision: str) -> None:
        """Show the read as queued as soon as a batch includes it; any usable result stays visible as stale."""
        self._begin(bid, revision)

    def _begin(self, bid: str, revision: str) -> dict[str, Any] | None:
        """Mark the read QUEUED for this revision, preserving any displayable result. Returns pending AI output."""
        now = iso(utcnow())
        with self.c.db.write() as conn:
            existing = conn.execute("SELECT * FROM tender_reads WHERE bid_number = ?", (bid,)).fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO tender_reads (bid_number, listing_revision, state, updated_at) VALUES (?, ?, ?, ?)",
                    (bid, revision, ReadState.QUEUED.value, now),
                )
                return None
            previous = read_result(existing)
            pending = json.loads(existing["ai_pending_json"]) if existing["ai_pending_json"] else None
            if pending is not None and pending.get("revision") != revision:
                pending = None
            conn.execute(
                "UPDATE tender_reads SET listing_revision = ?, state = ?, previous_result_json = ?, "
                "ai_pending_json = ?, error_code = NULL, updated_at = ? WHERE bid_number = ?",
                (
                    revision,
                    ReadState.QUEUED.value,
                    json.dumps(previous) if previous else None,
                    json.dumps(pending) if pending else None,
                    now,
                    bid,
                ),
            )
            return pending

    async def fail(self, bid: str, code: str) -> None:
        with self.c.db.write() as conn:
            conn.execute(
                "UPDATE tender_reads SET state = ?, error_code = ?, updated_at = ? WHERE bid_number = ?",
                (ReadState.FAILED.value, code, iso(utcnow()), bid),
            )
        if self.on_state is not None:
            await self.on_state(bid, ReadState.FAILED)

    # Read ---------------------------------------------------------------------

    async def read(self, bid_number: str, *, force: bool = False) -> ReadState:
        """Run one read. Raises ReadError(retryable=True) for the job layer to retry."""
        with self.c.db.read() as conn:
            tender = conn.execute(
                "SELECT bid_number, b_id, parent_b_id, title, listing_revision, is_open, end_at "
                "FROM tenders WHERE bid_number = ?",
                (bid_number,),
            ).fetchone()
        if tender is None:
            raise ReadError("tender_not_found", retryable=False)
        if not tender["is_open"] or (tender["end_at"] and parse_iso(tender["end_at"]) <= utcnow()):
            raise ReadError("tender_closed", retryable=False)
        if not force and self.is_fresh(bid_number):
            with self.c.db.read() as conn:
                state = conn.execute(
                    "SELECT state FROM tender_reads WHERE bid_number = ?", (bid_number,)
                ).fetchone()["state"]
            return ReadState(state)

        revision = tender["listing_revision"]
        pending = self._begin(bid_number, revision)
        started = utcnow()

        async def stage(state: ReadState) -> None:
            await self._set_state(bid_number, state)

        try:
            bundle = await self.c.reader.read(  # type: ignore[union-attr]
                TenderRef(bid_number, tender["b_id"], tender["parent_b_id"]), revision, stage
            )
        except ReadError as exc:
            if not exc.retryable:
                await self.fail(bid_number, exc.code)
            raise

        evidence = build_evidence(bundle.sources)
        await stage(ReadState.PARSE_LABELLED_RULES)
        requirements, conflicts = extract_rules(evidence.for_source(0))
        boq_rows, boq_truncated = parse_boq(evidence)
        discrepancy = quantity_conflict(evidence, boq_rows, requirements, boq_truncated)
        if discrepancy is not None:
            conflicts.append(discrepancy)

        model_input = budget_evidence(evidence)
        prompt = user_prompt(bid_number, tender["title"], model_input)
        input_hash = hashlib.sha256(f"{PROMPT_VERSION}\n{SYSTEM_PROMPT}\n{prompt}".encode()).hexdigest()

        ai: dict[str, Any] = {
            "items": [],
            "places": [],
            "special": [],
            "items_truncated": False,
            "places_truncated": False,
        }
        model_error: str | None = None
        tokens = (0, 0)
        model_id: str | None = None
        raw: dict[str, Any] | None = None

        # Freshness governs GeM downloads, not AI billing. After revalidation
        # reuse only a successfully validated summary of this exact model input.
        # Rebuild the rules, BoQ and source coordinates even on a cache hit.
        previous: dict[str, Any] = {}
        if not force and not pending:
            with self.c.db.read() as conn:
                row = conn.execute(
                    "SELECT previous_result_json FROM tender_reads WHERE bid_number = ?", (bid_number,)
                ).fetchone()
                if row and row["previous_result_json"]:
                    previous = json.loads(row["previous_result_json"])
        meta_before = previous.get("meta", {})
        reuse = bool(
            previous.get("state") in (ReadState.READY, ReadState.OCR_INCOMPLETE)
            and previous.get("ai")
            and meta_before.get("model_input_sha256") == input_hash
            and meta_before.get("model_id")
            and (self.c.model is None or meta_before["model_id"] == self.c.model.model_id)
        )

        if reuse:
            ai = previous["ai"]
            model_id = meta_before["model_id"]
        elif pending is not None and pending.get("input_hash") == input_hash:
            raw = pending.get("raw")
            model_error = pending.get("error_code")
            model_id = pending.get("model_id")
            tokens = (int(pending.get("input_tokens", 0)), int(pending.get("output_tokens", 0)))
        elif self.c.model is None:
            model_error = "ai_disabled"
        elif self.budget_exhausted():
            model_error = "ai_daily_budget_exhausted"
        else:
            await stage(ReadState.MODEL_READ)
            # Attachments can take minutes. An extension or a closure may have
            # been published since we collected the original document set.
            with self.c.db.read() as conn:
                current = conn.execute(
                    "SELECT listing_revision FROM tenders WHERE bid_number = ? AND is_open = 1 "
                    "AND (end_at IS NULL OR end_at > ?)",
                    (bid_number, iso(utcnow())),
                ).fetchone()
            if current is None or current["listing_revision"] != revision:
                code = "tender_closed" if current is None else "listing_changed"
                await self.fail(bid_number, code)
                raise ReadError(code, retryable=False)
            try:
                run = await run_extraction(
                    MeteredModel(self, self.c.model),
                    SYSTEM_PROMPT,
                    prompt,
                    self.c.settings.bedrock_extraction_max_tokens,
                )
            except ModelError as exc:
                if exc.retryable:
                    raise ReadError(f"model_{exc.code}", retryable=True) from exc
                log.warning("model call rejected", extra={"error_code": exc.code})
                model_error = exc.code if exc.code == "ai_daily_budget_exhausted" else f"model_{exc.code}"
            else:
                raw, model_error = run.raw, run.error_code
                tokens = (run.input_tokens, run.output_tokens)
                model_id = self.c.model.model_id
                self._save_pending(bid_number, revision, input_hash, run, model_id)

        await stage(ReadState.VALIDATE_EVIDENCE)
        dropped = int(meta_before.get("unsupported_claims_dropped", 0)) if reuse else 0
        if raw is not None:
            validated = EvidenceValidator(evidence, model_input.supplied_ids).validate(raw)
            ai = validated.as_json()
            dropped = validated.dropped
        ai["boq_truncated"] = boq_truncated

        await stage(ReadState.SAVE_RESULT)
        if model_error is not None:
            final = ReadState.MODEL_INCOMPLETE
        elif bundle.ocr_incomplete:
            final = ReadState.OCR_INCOMPLETE
        else:
            final = ReadState.READY

        warnings = list(bundle.warnings)
        if model_error is not None:
            warnings.append(
                "The AI summary could not be completed. Labelled fields from the bid document are shown."
            )
        if model_input.truncated:
            warnings.append(
                "The documents were longer than the AI reading limit; some text was not summarised."
            )
        if dropped:
            log.info("unsupported model claims dropped", extra={"count": dropped})

        cited: set[str] = set()
        for r in requirements:
            cited.update(r["evidence_ids"])
        for key in ("items", "places", "special"):
            for entry in ai[key]:
                cited.update(entry["evidence_ids"])
        for row in boq_rows:
            cited.update(row["evidence_ids"])
        meta = {
            "model_input_sha256": input_hash,
            "model_id": model_id,
            "warnings": warnings,
            "conflicts": conflicts,
            "source_incomplete": bundle.source_incomplete,
            "main_pdf_url": bundle.main_pdf_url,
            "unsupported_claims_dropped": dropped,
        }
        now = utcnow()
        with self.c.db.write() as conn:
            conn.execute(
                "UPDATE tender_reads SET state = ?, rules_json = ?, ai_json = ?, ai_pending_json = NULL, "
                "boq_json = ?, evidence_json = ?, warnings_json = ?, model_id = ?, model_version = ?, "
                "model_input_truncated = ?, ocr_incomplete = ?, attachments_expected = ?, attachments_read = ?, "
                "input_tokens = ?, output_tokens = ?, duration_ms = ?, completed_at = ?, checked_at = ?, "
                "error_code = ?, previous_result_json = NULL, updated_at = ? WHERE bid_number = ?",
                (
                    final.value,
                    json.dumps(requirements),
                    json.dumps(ai),
                    json.dumps(boq_rows),
                    json.dumps(evidence.references(cited)),
                    json.dumps(meta),
                    model_id,
                    PROMPT_VERSION,
                    int(model_input.truncated),
                    int(bundle.ocr_incomplete),
                    bundle.attachments_expected,
                    bundle.attachments_read,
                    tokens[0],
                    tokens[1],
                    int((now - started).total_seconds() * 1000),
                    iso(now),
                    iso(now),
                    model_error,
                    iso(now),
                    bid_number,
                ),
            )
        if self.on_state is not None:
            await self.on_state(bid_number, final)
        return final

    def _save_pending(self, bid: str, revision: str, input_hash: str, run: ModelRun, model_id: str) -> None:
        pending = {
            "revision": revision,
            "input_hash": input_hash,
            "raw": run.raw,
            "error_code": run.error_code,
            "model_id": model_id,
            "input_tokens": run.input_tokens,
            "output_tokens": run.output_tokens,
        }
        with self.c.db.write() as conn:
            conn.execute(
                "UPDATE tender_reads SET ai_pending_json = ?, updated_at = ? WHERE bid_number = ?",
                (json.dumps(pending), iso(utcnow()), bid),
            )
