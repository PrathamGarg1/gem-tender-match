"""Worker termination halfway through every read stage, then recovery in a new worker; retries and failures."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fakes.fake_gem import FakeDocument, FakeGemState
from fakes.tenders import bid_for, extraction_reply, publish_tender_pdf
from fixtures_common import fake_gem_overrides, make_gem_http
from support import HashingEmbedder, ScriptedModel
from support import test_settings as make_settings

from app.container import build_container
from app.db.database import iso, utcnow
from app.jobs.leases import WorkQueue
from app.jobs.states import ReadState
from app.jobs.worker import Worker


def insert_tender(container: Any, n: int) -> str:
    now = iso(utcnow())
    bid = bid_for(n)
    with container.db.write() as conn:
        conn.execute(
            "INSERT INTO tenders (bid_number, b_id, parent_b_id, title, category, quantity, end_at, is_open, "
            "listing_revision, catalog_version, first_seen_at, last_seen_at, updated_at) "
            "VALUES (?, ?, NULL, 'RO plant', 'Water', 2, '2030-01-15T09:30:00Z', 1, 'rev1', 1, ?, ?, ?)",
            (bid, str(9000000 + n), now, now, now),
        )
    return bid


@pytest.fixture
async def container(tmp_path: Path, gem_state: FakeGemState) -> AsyncIterator[Any]:
    settings = make_settings(tmp_path, **fake_gem_overrides(retry_delays_s="0,0,0", lease_seconds=30))
    model = ScriptedModel(extraction_reply)
    c = build_container(
        settings, embedder=HashingEmbedder(), gem=make_gem_http(settings, gem_state), model=model
    )
    c.db.migrate()
    yield c
    c.reader.close()
    await c.gem.aclose()
    c.db.close()


def read_state(c: Any, bid: str) -> str:
    with c.db.read() as conn:
        return str(conn.execute("SELECT state FROM tender_reads WHERE bid_number = ?", (bid,)).fetchone()[0])


STAGES = [
    ReadState.FETCH_MAIN_PDF,
    ReadState.DISCOVER_LINKS,
    ReadState.FETCH_ATTACHMENTS,
    ReadState.EXTRACT_NATIVE_TEXT,
    ReadState.PARSE_LABELLED_RULES,
    ReadState.MODEL_READ,
    ReadState.VALIDATE_EVIDENCE,
    ReadState.SAVE_RESULT,
]


@pytest.mark.parametrize("crash_at", STAGES, ids=[s.value for s in STAGES])
async def test_termination_at_every_stage_then_recovery(
    container: Any, gem_state: FakeGemState, crash_at: ReadState
) -> None:
    publish_tender_pdf(gem_state, 1)
    bid = insert_tender(container, 1)
    queue = WorkQueue(container.db, 30)
    queue.enqueue("tender_read", bid)
    container.reads.mark_queued(bid, "rev1")

    crashed = asyncio.Event()
    hooked = container.reads.on_state

    async def kill_at(b: str, state: ReadState) -> None:
        if state == crash_at and not crashed.is_set():
            crashed.set()
            raise asyncio.CancelledError
        if hooked is not None:
            await hooked(b, state)

    container.reads.on_state = kill_at
    first = Worker(container, container.jobs, queue)
    await first.run_once()
    await asyncio.wait(list(first._running.values()), timeout=20)
    assert crashed.is_set()
    with container.db.read() as conn:
        lease = conn.execute("SELECT status, owner FROM work_leases").fetchone()
    assert lease["status"] == "leased" and lease["owner"] == first.owner
    assert read_state(container, bid) == crash_at.value

    # A new process starts: leases from the dead worker are reclaimed and the read resumes.
    container.reads.on_state = hooked
    second = Worker(container, container.jobs, queue)
    second.recover()
    await second.drain()
    assert read_state(container, bid) == ReadState.READY.value
    with container.db.read() as conn:
        files = conn.execute("SELECT COUNT(*) FROM tender_files WHERE bid_number = ?", (bid,)).fetchone()[0]
        usage = conn.execute("SELECT COALESCE(SUM(calls), 0) FROM ai_usage_daily").fetchone()[0]
        lease = conn.execute("SELECT status, attempt_count FROM work_leases").fetchone()
    assert files == 1
    # Exactly one model call overall: a crash after the call reuses the stored output.
    assert len(container.model.calls) == 1 and usage == 1
    assert lease["status"] == "done" and lease["attempt_count"] == 2


async def test_retryable_failures_retry_then_fail_and_batch_still_completes(
    container: Any, gem_state: FakeGemState
) -> None:
    bid = insert_tender(container, 2)
    gem_state.documents["/showbidDocument/9000002"] = FakeDocument(b"busy", status=503)
    job_id = str(uuid.uuid4())
    now = iso(utcnow())
    with container.db.write() as conn:
        conn.execute(
            "INSERT INTO analysis_jobs (job_id, job_token_digest, status, current_batch_start, current_batch_end, "
            "next_candidate_index, total_candidates, created_at, expires_at) "
            "VALUES (?, 'x', 'processing', 1, 1, 2, 1, ?, '2099-01-01T00:00:00Z')",
            (job_id, now),
        )
        conn.execute(
            "INSERT INTO analysis_job_candidates (job_id, bid_number, search_position, hybrid_score, state) "
            "VALUES (?, ?, 1, 0.9, 'not_read')",
            (job_id, bid),
        )
    container.jobs._queue_batch(job_id, 1, 1)
    worker = container.worker
    await worker.drain()
    with container.db.read() as conn:
        lease = conn.execute("SELECT status, attempt_count, last_error_code FROM work_leases").fetchone()
        read = conn.execute("SELECT state, error_code FROM tender_reads").fetchone()
        job = conn.execute("SELECT status FROM analysis_jobs").fetchone()
    assert (lease["status"], lease["attempt_count"]) == ("failed", 4)
    assert read["state"] == "FAILED" and read["error_code"] in ("http_503", "circuit_open")
    assert job["status"] == "batch_ready"
    assert container.model.calls == []


async def test_transient_failure_recovers_on_retry(container: Any, gem_state: FakeGemState) -> None:
    bid = insert_tender(container, 3)
    gem_state.documents["/showbidDocument/9000003"] = FakeDocument(b"busy", status=503)
    queue = WorkQueue(container.db, 30)
    queue.enqueue("tender_read", bid)
    worker = Worker(container, container.jobs, queue)
    await worker.run_once()
    await asyncio.wait(list(worker._running.values()), timeout=10)
    assert read_state(container, bid) == ReadState.RETRYING.value
    publish_tender_pdf(gem_state, 3)
    await worker.drain()
    assert read_state(container, bid) == ReadState.READY.value


async def test_lease_mechanics(container: Any) -> None:
    queue = WorkQueue(container.db, 30)
    assert queue.enqueue("tender_read", "A") is True
    assert queue.enqueue("tender_read", "A") is False
    assert queue.enqueue("tender_read", "B", priority=5)
    leases = queue.claim("w1", 10)
    assert [lease.subject for lease in leases] == ["B", "A"]
    assert queue.claim("w2", 10) == []
    assert queue.heartbeat("tender_read:A", "w1")
    assert not queue.heartbeat("tender_read:A", "w2")
    later = utcnow().replace(year=utcnow().year + 1)
    assert queue.reclaim(now=later) == 2
    again = queue.claim("w2", 1, now=later)
    assert again[0].attempt_count == 2
    queue.complete("tender_read:B", "w2")
    assert queue.enqueue("tender_read", "B") is True
    # The catalog lock row is never touched by tender-read recovery.
    with container.db.write() as conn:
        conn.execute(
            "INSERT INTO work_leases (work_key, kind, subject, status, owner, lease_until, attempt_count, "
            "next_attempt_at, created_at, updated_at) VALUES ('catalog-run-lock', 'catalog', 'r', 'leased', 'run', "
            "'2000-01-01T00:00:00Z', 1, '2000-01-01T00:00:00Z', '2000-01-01T00:00:00Z', '2000-01-01T00:00:00Z')"
        )
    queue.reclaim(all_leased=True)
    with container.db.read() as conn:
        assert conn.execute("SELECT status FROM work_leases WHERE kind = 'catalog'").fetchone()[0] == "leased"


async def test_recovery_skips_closed_and_expired_jobs_without_work_or_model_calls(container: Any) -> None:
    job_id = str(uuid.uuid4())
    bids = [insert_tender(container, n) for n in (1, 2)]
    with container.db.write() as conn:
        conn.execute(
            "INSERT INTO analysis_jobs (job_id, job_token_digest, status, current_batch_start, current_batch_end, "
            "next_candidate_index, total_candidates, created_at, expires_at) "
            "VALUES (?, 'x', 'processing', 1, 2, 3, 2, ?, '2099-01-01T00:00:00Z')",
            (job_id, iso(utcnow())),
        )
        conn.executemany(
            "INSERT INTO analysis_job_candidates (job_id, bid_number, search_position, hybrid_score, state) "
            "VALUES (?, ?, ?, 0.9, 'not_read')",
            [(job_id, bid, i) for i, bid in enumerate(bids, 1)],
        )
        conn.execute("UPDATE tenders SET is_open=0 WHERE bid_number=?", (bids[0],))
        conn.execute("UPDATE tenders SET end_at='2020-01-01T00:00:00Z' WHERE bid_number=?", (bids[1],))
    container.worker.recover()
    await container.worker.drain()
    job = container.jobs.snapshot(job_id)
    assert job.status == "batch_ready" and job.ready_count == job.processed_count == 0
    assert all(not c.is_open for c in job.candidates)
    assert not container.model.calls
    with container.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM work_leases WHERE kind='tender_read'").fetchone()[0] == 0


async def test_recover_unqueued_job_and_new_listing_revision(container: Any, gem_state: FakeGemState) -> None:
    """A crash after committing the job and before enqueue must not strand it."""
    bid = insert_tender(container, 1)
    publish_tender_pdf(gem_state, 1)
    job_id = str(uuid.uuid4())
    with container.db.write() as conn:
        conn.execute(
            "INSERT INTO analysis_jobs (job_id, job_token_digest, status, current_batch_start, current_batch_end, "
            "next_candidate_index, total_candidates, created_at, expires_at) "
            "VALUES (?, 'x', 'processing', 1, 1, 2, 1, ?, '2099-01-01T00:00:00Z')",
            (job_id, iso(utcnow())),
        )
        conn.execute(
            "INSERT INTO analysis_job_candidates (job_id, bid_number, search_position, hybrid_score, state) "
            "VALUES (?, ?, 1, 0.9, 'not_read')",
            (job_id, bid),
        )
    worker = container.worker
    worker.recover()
    await worker.drain()
    assert container.jobs.snapshot(job_id).ready_count == 1
    with container.db.write() as conn:
        conn.execute("UPDATE analysis_jobs SET status='processing' WHERE job_id=?", (job_id,))
        conn.execute("UPDATE tenders SET listing_revision='new' WHERE bid_number=?", (bid,))
    assert container.jobs.snapshot(job_id).ready_count == 0
    worker.maintenance()
    await worker.drain()
    assert container.jobs.snapshot(job_id).ready_count == 1
    # The listing changed, but this test republishes the exact same document.
    # Refresh the revision and references without paying for extraction twice.
    with container.db.read() as conn:
        assert (
            conn.execute("SELECT listing_revision FROM tender_reads WHERE bid_number=?", (bid,)).fetchone()[0]
            == "new"
        )
        assert (
            conn.execute(
                "SELECT COUNT(DISTINCT listing_revision) FROM tender_files WHERE bid_number=?", (bid,)
            ).fetchone()[0]
            == 2
        )
    assert len(container.model.calls) == 1
