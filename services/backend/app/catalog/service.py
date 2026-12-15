"""Scheduled and manual catalog refresh and full index rebuild.

The worker and the owner dashboard share a durable lock. Each run
walks the open-tender list into staging rows with page checkpoints, embeds only
new or changed title/category inputs (all rows for a rebuild), builds and
verifies a new vector matrix, then commits tenders, closures, embeddings, FTS
rows and catalog_version in one transaction before swapping the served matrix.
A failed run leaves the served catalog and index unchanged. Catalog runs never
download tender PDFs or call Bedrock.
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import math
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

import numpy as np

from app.api.models import CatalogRun, CatalogRunMode, CatalogStatus
from app.catalog.walk import (
    BACKOFF_CODES,
    QUICK_BACKOFF_RETRIES,
    THROTTLE_CODES,
    AdaptiveGate,
    WalkProgress,
)
from app.db.database import get_setting, iso, parse_iso, set_setting, utcnow
from app.db.tenders import open_count
from app.gem.client import GemListClient
from app.gem.http import FetchError
from app.gem.listing import ListPage, SchemaDriftError, TenderRow, normalize_row
from app.search.text import index_input
from app.search.vectors import VectorSnapshot, build_snapshot, snapshot_to_npz

if TYPE_CHECKING:
    from app.container import Container

log = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))
LOCK_KEY = "catalog-run-lock"
ACTIVE = ("running", "cancelling")
RESUMABLE = ("interrupted", "cancelled", "failed")
LOCK_TTL_S = 300


class CatalogConflictError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


class RunCancelledError(Exception):
    pass


@dataclass
class _WalkState:
    seen: int = 0
    num_found: int | None = None
    empty_page: int | None = None


class CatalogService:
    def __init__(self, container: Container) -> None:
        self.c = container
        self._tasks: dict[str, asyncio.Task[None]] = {}

    # Queries ----------------------------------------------------------------

    def _run_model(self, row: sqlite3.Row, latest_id: str | None) -> CatalogRun:
        started = parse_iso(row["started_at"])
        window = timedelta(hours=self.c.settings.catalog_resume_max_age_hours)
        resumable = row["status"] in RESUMABLE and row["run_id"] == latest_id and utcnow() - started <= window
        return CatalogRun(
            run_id=row["run_id"],
            mode=CatalogRunMode(row["mode"]),
            status=row["status"],
            phase=row["phase"],
            page=row["page"],
            total_pages=row["total_pages"],
            num_found=row["num_found"],
            seen=row["seen"],
            new_count=row["new_count"],
            changed_count=row["changed_count"],
            closed_count=row["closed_count"],
            embedded_count=row["embedded_count"],
            error_count=row["error_count"] + row["schema_error_count"],
            error_code=row["error_code"],
            started_at=started,
            finished_at=parse_iso(row["finished_at"]) if row["finished_at"] else None,
            resumable=resumable,
        )

    def _latest_id(self, conn: sqlite3.Connection) -> str | None:
        row = conn.execute(
            "SELECT run_id FROM catalog_runs ORDER BY started_at DESC, rowid DESC LIMIT 1"
        ).fetchone()
        return None if row is None else str(row[0])

    def get(self, run_id: str) -> CatalogRun | None:
        with self.c.db.read() as conn:
            row = conn.execute("SELECT * FROM catalog_runs WHERE run_id = ?", (run_id,)).fetchone()
            latest = self._latest_id(conn)
        return None if row is None else self._run_model(row, latest)

    def list_runs(self, limit: int = 20) -> list[CatalogRun]:
        with self.c.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM catalog_runs ORDER BY started_at DESC, rowid DESC LIMIT ?", (limit,)
            ).fetchall()
            latest = self._latest_id(conn)
        return [self._run_model(r, latest) for r in rows]

    def status(self) -> CatalogStatus:
        with self.c.db.read() as conn:
            refreshed = get_setting(conn, "last_successful_refresh_at")
            version = int(get_setting(conn, "catalog_version") or 0)
            index_version = get_setting(conn, "index_version")
            count = open_count(conn)
            active = conn.execute(
                "SELECT * FROM catalog_runs WHERE status IN ('running','cancelling') "
                "ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            latest = self._latest_id(conn)
        refreshed_at = parse_iso(refreshed) if refreshed else None
        stale = refreshed_at is None or utcnow() - refreshed_at > timedelta(hours=24)
        return CatalogStatus(
            daily_refresh_hour_ist=self.c.settings.daily_refresh_hour_ist,
            last_successful_refresh_at=refreshed_at,
            open_tenders=count,
            catalog_version=version,
            index_version=index_version,
            stale=stale,
            current_run=None if active is None else self._run_model(active, latest),
        )

    # Lock -------------------------------------------------------------------

    def _acquire_lock(self, conn: sqlite3.Connection, run_id: str) -> None:
        now = utcnow()
        row = conn.execute("SELECT * FROM work_leases WHERE work_key = ?", (LOCK_KEY,)).fetchone()
        if (
            row is not None
            and row["status"] == "leased"
            and row["owner"] != run_id
            and row["lease_until"]
            and parse_iso(row["lease_until"]) > now
        ):
            raise CatalogConflictError("catalog_run_active", "Another catalog run is active.")
        conn.execute(
            "INSERT INTO work_leases (work_key, kind, subject, status, owner, lease_until, heartbeat_at, "
            "attempt_count, next_attempt_at, created_at, updated_at) "
            "VALUES (?, 'catalog', ?, 'leased', ?, ?, ?, 1, ?, ?, ?) "
            "ON CONFLICT(work_key) DO UPDATE SET subject = excluded.subject, status = 'leased', "
            "owner = excluded.owner, lease_until = excluded.lease_until, heartbeat_at = excluded.heartbeat_at, "
            "attempt_count = work_leases.attempt_count + 1, updated_at = excluded.updated_at",
            (
                LOCK_KEY,
                run_id,
                run_id,
                iso(now + timedelta(seconds=LOCK_TTL_S)),
                iso(now),
                iso(now),
                iso(now),
                iso(now),
            ),
        )

    def _heartbeat(self, conn: sqlite3.Connection, run_id: str) -> None:
        now = utcnow()
        conn.execute(
            "UPDATE work_leases SET lease_until = ?, heartbeat_at = ?, updated_at = ? "
            "WHERE work_key = ? AND owner = ?",
            (iso(now + timedelta(seconds=LOCK_TTL_S)), iso(now), iso(now), LOCK_KEY, run_id),
        )

    def _release(self, conn: sqlite3.Connection, run_id: str) -> None:
        conn.execute(
            "UPDATE work_leases SET status = 'done', lease_until = NULL, updated_at = ? "
            "WHERE work_key = ? AND owner = ?",
            (iso(utcnow()), LOCK_KEY, run_id),
        )

    def recover_after_restart(self) -> int:
        """Mark runs left running by a dead process as interrupted so they can be resumed."""
        with self.c.db.write() as conn:
            cur = conn.execute(
                "UPDATE catalog_runs SET status = 'interrupted', updated_at = ? "
                "WHERE status IN ('running', 'cancelling')",
                (iso(utcnow()),),
            )
            conn.execute(
                "UPDATE work_leases SET status = 'done', lease_until = NULL WHERE work_key = ?", (LOCK_KEY,)
            )
        return cur.rowcount

    # Commands ---------------------------------------------------------------

    def refresh_if_due(self, now: datetime | None = None) -> str | None:
        """Refresh once per IST date, including catch-up after a late start.

        A manual refresh/rebuild after the scheduled time satisfies the daily
        run. Persisted idempotency protects against duplicate worker ticks,
        restarts and immediate retries of a cancelled or failed run.
        """
        hour = self.c.settings.daily_refresh_hour_ist
        if hour is None:
            return None
        local = (now or utcnow()).astimezone(IST)
        if local.hour < hour:
            return None
        scheduled = local.replace(hour=hour, minute=0, second=0, microsecond=0)
        with self.c.db.read() as conn:
            refreshed = get_setting(conn, "last_successful_refresh_at")
        if refreshed and parse_iso(refreshed) >= scheduled:
            return None
        try:
            run, created = self.start(CatalogRunMode.refresh, f"daily:{local.date().isoformat()}")
        except CatalogConflictError as exc:
            if exc.code == "catalog_run_active":
                return None
            raise
        if not created:
            return None
        self.launch(run.run_id)
        return run.run_id

    def start(self, mode: CatalogRunMode, idempotency_key: str) -> tuple[CatalogRun, bool]:
        """Create a run. Returns (run, created). Raises CatalogConflictError for 409 cases."""
        hasher = self.c.hasher
        scope = f"admin:catalog:{mode.value}"
        key_digest = hasher.idempotency_key_digest(scope, idempotency_key)
        request_digest = hasher.request_digest(scope, {"mode": mode.value})
        now = utcnow()
        run_id = str(uuid.uuid4())
        with self.c.db.write() as conn:
            existing = conn.execute(
                "SELECT * FROM idempotency_keys WHERE endpoint_scope = ? AND key_digest = ? AND expires_at > ?",
                (scope, key_digest, iso(now)),
            ).fetchone()
            if existing is not None:
                if existing["request_hmac_digest"] != request_digest:
                    raise CatalogConflictError(
                        "idempotency_conflict", "Idempotency-Key reused for another request."
                    )
                replay_id = str(existing["result_reference"])
                row = conn.execute("SELECT * FROM catalog_runs WHERE run_id = ?", (replay_id,)).fetchone()
                return self._run_model(row, self._latest_id(conn)), False
            self._acquire_lock(conn, run_id)
            conn.execute(
                "INSERT INTO catalog_runs (run_id, mode, status, phase, checkpoint_json, started_at, updated_at) "
                "VALUES (?, ?, 'running', 'walk', ?, ?, ?)",
                (run_id, mode.value, json.dumps(WalkProgress().to_checkpoint()), iso(now), iso(now)),
            )
            conn.execute(
                "INSERT INTO idempotency_keys (key_digest, endpoint_scope, request_hmac_digest, status, "
                "result_reference, response_code, created_at, expires_at) VALUES (?, ?, ?, 'completed', ?, 202, ?, ?)",
                (key_digest, scope, request_digest, run_id, iso(now), iso(now + timedelta(hours=24))),
            )
            row = conn.execute("SELECT * FROM catalog_runs WHERE run_id = ?", (run_id,)).fetchone()
            run = self._run_model(row, run_id)
        return run, True

    def resume(self, run_id: str) -> CatalogRun:
        with self.c.db.write() as conn:
            row = conn.execute("SELECT * FROM catalog_runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise CatalogConflictError("not_found", "Catalog run not found.")
            if not self._run_model(row, self._latest_id(conn)).resumable:
                raise CatalogConflictError("not_resumable", "This run cannot be resumed.")
            self._acquire_lock(conn, run_id)
            conn.execute(
                "UPDATE catalog_runs SET status = 'running', error_code = NULL, finished_at = NULL, updated_at = ? "
                "WHERE run_id = ?",
                (iso(utcnow()), run_id),
            )
            row = conn.execute("SELECT * FROM catalog_runs WHERE run_id = ?", (run_id,)).fetchone()
            return self._run_model(row, run_id)

    def cancel(self, run_id: str) -> CatalogRun:
        with self.c.db.write() as conn:
            row = conn.execute("SELECT * FROM catalog_runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise CatalogConflictError("not_found", "Catalog run not found.")
            if row["status"] == "running":
                conn.execute(
                    "UPDATE catalog_runs SET status = 'cancelling', updated_at = ? WHERE run_id = ?",
                    (iso(utcnow()), run_id),
                )
            row = conn.execute("SELECT * FROM catalog_runs WHERE run_id = ?", (run_id,)).fetchone()
            return self._run_model(row, self._latest_id(conn))

    def launch(self, run_id: str) -> asyncio.Task[None]:
        task = asyncio.get_running_loop().create_task(self.execute(run_id))
        self._tasks[run_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(run_id, None))
        return task

    async def wait(self, run_id: str) -> None:
        task = self._tasks.get(run_id)
        if task is not None:
            await task

    # Execution --------------------------------------------------------------

    def _load(self, run_id: str) -> sqlite3.Row:
        with self.c.db.read() as conn:
            row: sqlite3.Row = conn.execute(
                "SELECT * FROM catalog_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        return row

    def _update(self, run_id: str, **fields: Any) -> None:
        fields["updated_at"] = iso(utcnow())
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self.c.db.write() as conn:
            conn.execute(f"UPDATE catalog_runs SET {cols} WHERE run_id = ?", [*fields.values(), run_id])
            self._heartbeat(conn, run_id)

    def _check_cancel(self, run_id: str) -> None:
        if self._load(run_id)["status"] == "cancelling":
            raise RunCancelledError

    def _finish(self, run_id: str, status: str, error_code: str | None = None) -> None:
        now = iso(utcnow())
        with self.c.db.write() as conn:
            conn.execute(
                "UPDATE catalog_runs SET status = ?, error_code = ?, finished_at = ?, updated_at = ? WHERE run_id = ?",
                (status, error_code, now, now, run_id),
            )
            self._release(conn, run_id)

    async def execute(self, run_id: str) -> None:
        try:
            row = self._load(run_id)
            checkpoint = json.loads(row["checkpoint_json"] or "{}")
            if row["phase"] in ("walk", "walk_retrying"):
                await self._walk(run_id, checkpoint)
            self._check_cancel(run_id)
            snapshot = await self._embed_and_build(run_id)
            self._check_cancel(run_id)
            self._commit(run_id, snapshot)
        except RunCancelledError:
            self._finish(run_id, "cancelled")
            log.info("catalog run cancelled", extra={"run_id": run_id})
        except SchemaDriftError:
            self._finish(run_id, "failed", "schema_drift")
            log.error("catalog run failed: GeM list schema drift", extra={"run_id": run_id})
        except FetchError as exc:
            self._finish(run_id, "failed", exc.code)
            log.error("catalog run failed", extra={"run_id": run_id, "error_code": exc.code})
        except Exception as exc:
            self._finish(run_id, "failed", "internal_error")
            log.exception("catalog run failed", extra={"run_id": run_id, "error_type": type(exc).__name__})

    async def _fetch_page_with_retries(
        self, client: GemListClient, run_id: str, page: int, gate: AdaptiveGate
    ) -> ListPage:
        delays = self.c.settings.retry_delays
        attempt = 0
        quick = 0
        while True:
            self._check_cancel(run_id)
            await self._sleep(run_id, gate.pause_remaining())
            try:
                async with gate.slot():
                    return await client.page(page)
            except FetchError as exc:
                # The gate has already halved or gone serial. A back-off retries after its pause
                # (Retry-After) a few times before falling back to the run-level delays.
                quick_retry = exc.code in BACKOFF_CODES and not gate.serial and quick < QUICK_BACKOFF_RETRIES
                if not (exc.retryable or exc.code in THROTTLE_CODES) or (
                    not quick_retry and attempt >= len(delays)
                ):
                    raise
                with self.c.db.write() as conn:
                    conn.execute(
                        "UPDATE catalog_runs SET phase = 'walk_retrying', error_count = error_count + 1, "
                        "updated_at = ? WHERE run_id = ?",
                        (iso(utcnow()), run_id),
                    )
                    self._heartbeat(conn, run_id)
                if quick_retry:
                    quick += 1  # the pause is waited out at the top of the loop
                    continue
                delay = delays[attempt]
                attempt += 1
                await self._sleep(run_id, delay)

    async def _sleep(self, run_id: str, delay: float) -> None:
        """Sleep in short steps so a cancel request is honoured promptly."""
        waited = 0.0
        while waited < delay:
            step = min(0.5, delay - waited)
            await asyncio.sleep(step)
            waited += step
            self._check_cancel(run_id)

    async def _walk_page(
        self,
        client: GemListClient,
        run_id: str,
        page: int,
        gate: AdaptiveGate,
        progress: WalkProgress,
        state: _WalkState,
    ) -> None:
        listing = await self._fetch_page_with_retries(client, run_id, page, gate)
        if page == 1 and listing.docs:
            progress.page_size = max(progress.page_size, len(listing.docs))
        z_is_ist = self.c.settings.gem_end_date_z_is_ist
        schema_errors = 0
        rows: list[TenderRow] = []
        for doc in listing.docs:
            normalized = normalize_row(doc, z_is_ist_wallclock=z_is_ist)
            if normalized is None:
                schema_errors += 1
            else:
                rows.append(normalized)
        progress.complete(page)
        # Rows and the checkpoint that records their page commit together.
        with self.c.db.write() as conn:
            conn.executemany(
                "INSERT INTO catalog_run_rows (run_id, bid_number, row_json, listing_revision, page) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(run_id, bid_number) DO UPDATE SET "
                "row_json = excluded.row_json, listing_revision = excluded.listing_revision",
                [(run_id, r.bid_number, r.to_json(), r.listing_revision, page) for r in rows],
            )
            seen = conn.execute(
                "SELECT COUNT(*) FROM catalog_run_rows WHERE run_id = ?", (run_id,)
            ).fetchone()[0]
            total_pages = (
                max(1, math.ceil(listing.num_found / progress.page_size))
                if listing.num_found
                else progress.completed
            )
            conn.execute(
                "UPDATE catalog_runs SET phase = 'walk', page = ?, num_found = ?, total_pages = ?, seen = ?, "
                "schema_error_count = schema_error_count + ?, checkpoint_json = ?, updated_at = ? WHERE run_id = ?",
                (
                    progress.completed,
                    listing.num_found,
                    total_pages,
                    seen,
                    schema_errors,
                    json.dumps(progress.to_checkpoint()),
                    iso(utcnow()),
                    run_id,
                ),
            )
            self._heartbeat(conn, run_id)
        state.seen = seen
        state.num_found = listing.num_found
        if not listing.docs:
            state.empty_page = min(page, state.empty_page or page)

    async def _walk(self, run_id: str, checkpoint: dict[str, Any]) -> None:
        """Fetch list pages concurrently, in page order, up to GEM_LIST_CONCURRENCY at a time.

        Page 1 goes alone first (it sets the page size and numFound). Pages past the expected
        last page go one at a time, as numFound can move during a walk; the walk stops after an
        empty page, once seen reaches numFound, or 50 pages past the expected end.
        """
        assert self.c.gem is not None
        settings = self.c.settings
        client = GemListClient(self.c.gem)
        progress = WalkProgress.from_checkpoint(checkpoint)
        gate = AdaptiveGate(
            settings.gem_list_concurrency,
            1.0 / settings.gem_bidplus_rps,
            initial=settings.gem_list_initial_concurrency,
            cooldown_s=settings.gem_list_backoff_cooldown_s,
            default_pause_s=settings.gem_list_backoff_pause_s,
        )
        row = self._load(run_id)
        state = _WalkState(seen=int(row["seen"] or 0), num_found=row["num_found"])
        tasks: set[asyncio.Task[None]] = set()

        def reap(finished: set[asyncio.Task[None]]) -> None:
            for task in finished:
                tasks.discard(task)
                task.result()

        async def drain(below: int) -> None:
            while len(tasks) >= below:
                finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                reap(finished)

        page = progress.watermark + 1
        try:
            while True:
                self._check_cancel(run_id)
                while progress.is_done(page):
                    page += 1
                expected = math.ceil(state.num_found / progress.page_size) if state.num_found else 0
                if state.empty_page is not None and page > state.empty_page:
                    break
                if state.num_found is not None and state.seen >= state.num_found:
                    break
                if state.num_found is not None and page > expected + 51:
                    break
                if page > expected:
                    # Sequential: wait for everything in flight, then re-check the stop rules.
                    if tasks:
                        await drain(1)
                        continue
                    await self._walk_page(client, run_id, page, gate, progress, state)
                    page += 1
                    continue
                await drain(gate.limit)
                tasks.add(asyncio.create_task(self._walk_page(client, run_id, page, gate, progress, state)))
                page += 1
            await drain(1)
        finally:
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
        if gate.degraded:
            log.warning(
                "catalog walk was slowed by GeM",
                extra={
                    "run_id": run_id,
                    "error_code": gate.serial_reason or gate.last_backoff_reason,
                    "backoffs": gate.backoffs,
                    "concurrency": gate.limit,
                    "peak_concurrency": gate.peak_limit,
                },
            )
        with self.c.db.write() as conn:
            seen = conn.execute(
                "SELECT COUNT(*) FROM catalog_run_rows WHERE run_id = ?", (run_id,)
            ).fetchone()[0]
            if seen == 0:
                raise SchemaDriftError("walk returned no rows")
            conn.execute(
                "UPDATE catalog_runs SET phase = 'embed', checkpoint_json = ?, updated_at = ? WHERE run_id = ?",
                (json.dumps({"walk_complete": True}), iso(utcnow()), run_id),
            )

    def _rows_to_embed(self, run_id: str, mode: str, model_id: str) -> list[tuple[str, str]]:
        with self.c.db.read() as conn:
            staged = conn.execute(
                "SELECT s.bid_number, s.row_json, e.input_text AS current_input, e.model_id AS current_model "
                "FROM catalog_run_rows s LEFT JOIN embeddings e ON e.bid_number = s.bid_number "
                "WHERE s.run_id = ? AND s.bid_number NOT IN "
                "(SELECT bid_number FROM catalog_run_embeddings WHERE run_id = ?) ORDER BY s.bid_number",
                (run_id, run_id),
            ).fetchall()
        todo: list[tuple[str, str]] = []
        for row in staged:
            tender = TenderRow.from_json(row["row_json"])
            text = index_input(tender.title, tender.category)
            if mode == "rebuild" or row["current_input"] != text or row["current_model"] != model_id:
                todo.append((row["bid_number"], text))
        return todo

    async def _embed_and_build(self, run_id: str) -> VectorSnapshot:
        embedder = self.c.embedder
        if embedder is None:
            raise FetchError("embedding_model_unavailable", retryable=False)
        row = self._load(run_id)
        self._update(run_id, phase="embed")
        todo = self._rows_to_embed(run_id, row["mode"], embedder.model_id)
        # Enough rows per checkpoint to give every embedding worker two full batches.
        settings = self.c.settings
        per_checkpoint = settings.embedding_workers * settings.embedding_batch_size * 2
        for start in range(0, len(todo), per_checkpoint):
            self._check_cancel(run_id)
            chunk = todo[start : start + per_checkpoint]
            matrix = await asyncio.to_thread(embedder.embed_documents, [t for _, t in chunk])
            with self.c.db.write() as conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO catalog_run_embeddings (run_id, bid_number, vector, input_text) "
                    "VALUES (?, ?, ?, ?)",
                    [
                        (run_id, bid, matrix[i].astype(np.float32).tobytes(), text)
                        for i, (bid, text) in enumerate(chunk)
                    ],
                )
                done = conn.execute(
                    "SELECT COUNT(*) FROM catalog_run_embeddings WHERE run_id = ?", (run_id,)
                ).fetchone()[0]
                conn.execute(
                    "UPDATE catalog_runs SET embedded_count = ?, updated_at = ? WHERE run_id = ?",
                    (done, iso(utcnow()), run_id),
                )
                self._heartbeat(conn, run_id)

        self._update(run_id, phase="build_index")
        with self.c.db.read() as conn:
            version = int(get_setting(conn, "catalog_version") or 0) + 1
            rows = conn.execute(
                "SELECT s.bid_number, COALESCE(r.vector, CASE WHEN e.model_id = ? THEN e.vector END) AS vector "
                "FROM catalog_run_rows s "
                "LEFT JOIN catalog_run_embeddings r ON r.run_id = s.run_id AND r.bid_number = s.bid_number "
                "LEFT JOIN embeddings e ON e.bid_number = s.bid_number "
                "WHERE s.run_id = ? ORDER BY s.bid_number",
                (embedder.model_id, run_id),
            ).fetchall()
        missing = [r["bid_number"] for r in rows if r["vector"] is None]
        if missing:
            raise FetchError("embedding_missing", retryable=False)
        dims = embedder.dimensions
        matrix = np.frombuffer(b"".join(r["vector"] for r in rows), dtype=np.float32).reshape(-1, dims).copy()
        snapshot = build_snapshot(
            version, embedder.model_id, embedder.model_revision, [r["bid_number"] for r in rows], matrix, dims
        )
        manifest = {
            "catalog_version": version,
            "model_id": embedder.model_id,
            "model_revision": embedder.model_revision,
            "dimensions": dims,
            "rows": len(rows),
            "run_id": run_id,
            "built_at": iso(utcnow()),
        }
        prefix = f"search-index/{version}"
        data = snapshot_to_npz(snapshot)
        try:
            self.c.objects.put_bytes(f"{prefix}/vectors.npz", data, "application/octet-stream")
            self.c.objects.put_bytes(
                f"{prefix}/manifest.json", json.dumps(manifest).encode(), "application/json"
            )
        except Exception as exc:
            # Keep the previous version live. A resume rewrites both files before publishing.
            full = isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT)
            code = "index_storage_full" if full else "index_write_failed"
            log.error("index write failed", extra={"run_id": run_id, "error_type": type(exc).__name__})
            raise FetchError(code, retryable=False) from exc
        self._update(run_id, target_catalog_version=version, phase="commit")
        return snapshot

    def _commit(self, run_id: str, snapshot: VectorSnapshot) -> None:
        embedder = self.c.embedder
        assert embedder is not None
        now = iso(utcnow())
        version = snapshot.catalog_version
        with self.c.db.write() as conn:
            current = int(get_setting(conn, "catalog_version") or 0)
            if current + 1 != version:
                raise FetchError("catalog_version_moved", retryable=False)
            staged = conn.execute(
                "SELECT s.row_json, t.listing_revision AS old_revision, t.bid_number AS existing "
                "FROM catalog_run_rows s LEFT JOIN tenders t ON t.bid_number = s.bid_number WHERE s.run_id = ?",
                (run_id,),
            ).fetchall()
            new_count = changed_count = 0
            for row in staged:
                tender = TenderRow.from_json(row["row_json"])
                if row["existing"] is None:
                    new_count += 1
                elif row["old_revision"] != tender.listing_revision:
                    changed_count += 1
                conn.execute(
                    "INSERT INTO tenders (bid_number, b_id, parent_b_id, title, category, quantity, ministry, "
                    "department, end_at, goods, custom_item, high_value, is_open, listing_revision, catalog_version, "
                    "first_seen_at, last_seen_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?,?) "
                    "ON CONFLICT(bid_number) DO UPDATE SET b_id = excluded.b_id, parent_b_id = excluded.parent_b_id, "
                    "title = excluded.title, category = excluded.category, quantity = excluded.quantity, "
                    "ministry = excluded.ministry, department = excluded.department, end_at = excluded.end_at, "
                    "goods = excluded.goods, custom_item = excluded.custom_item, high_value = excluded.high_value, "
                    "is_open = 1, catalog_version = excluded.catalog_version, last_seen_at = excluded.last_seen_at, "
                    "updated_at = CASE WHEN tenders.listing_revision = excluded.listing_revision "
                    "THEN tenders.updated_at ELSE excluded.updated_at END, "
                    "listing_revision = excluded.listing_revision",
                    (
                        tender.bid_number,
                        tender.b_id,
                        tender.parent_b_id,
                        tender.title,
                        tender.category,
                        tender.quantity,
                        tender.ministry,
                        tender.department,
                        tender.end_at,
                        _flag(tender.goods),
                        _flag(tender.custom_item),
                        _flag(tender.high_value),
                        tender.listing_revision,
                        version,
                        now,
                        now,
                        now,
                    ),
                )
            closed = conn.execute(
                "UPDATE tenders SET is_open = 0, updated_at = ? WHERE is_open = 1 AND bid_number NOT IN "
                "(SELECT bid_number FROM catalog_run_rows WHERE run_id = ?)",
                (now, run_id),
            ).rowcount
            conn.execute(
                "INSERT INTO embeddings (bid_number, model_id, dimensions, vector, input_text, catalog_version, "
                "updated_at) SELECT bid_number, ?, ?, vector, input_text, ?, ? FROM catalog_run_embeddings "
                "WHERE run_id = ? ON CONFLICT(bid_number) DO UPDATE SET model_id = excluded.model_id, "
                "dimensions = excluded.dimensions, vector = excluded.vector, input_text = excluded.input_text, "
                "catalog_version = excluded.catalog_version, updated_at = excluded.updated_at",
                (embedder.model_id, embedder.dimensions, version, now, run_id),
            )
            conn.execute("DELETE FROM tender_fts")
            conn.execute(
                "INSERT INTO tender_fts (bid_number, title, category) "
                "SELECT bid_number, title, COALESCE(category, '') FROM tenders WHERE is_open = 1"
            )
            fts_rows = conn.execute("SELECT COUNT(*) FROM tender_fts").fetchone()[0]
            open_rows = conn.execute("SELECT COUNT(*) FROM tenders WHERE is_open = 1").fetchone()[0]
            if fts_rows != open_rows or open_rows != len(snapshot.bid_numbers):
                raise FetchError("index_check_failed", retryable=False)
            set_setting(conn, "catalog_version", str(version))
            set_setting(conn, "last_successful_refresh_at", now)
            set_setting(conn, "embedding_model_revision", snapshot.model_revision)
            set_setting(
                conn, "index_version", f"{version}:{snapshot.model_id}@{snapshot.model_revision[:12]}"
            )
            conn.execute(
                "UPDATE catalog_runs SET status = 'succeeded', phase = 'done', new_count = ?, changed_count = ?, "
                "closed_count = ?, finished_at = ?, updated_at = ? WHERE run_id = ?",
                (new_count, changed_count, closed, now, now, run_id),
            )
            conn.execute("DELETE FROM catalog_run_rows WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM catalog_run_embeddings WHERE run_id = ?", (run_id,))
            self._release(conn, run_id)
        # Single reference assignment: readers see either the old or the new matrix.
        self.c.vectors.swap(snapshot)
        log.info(
            "catalog run committed",
            extra={"run_id": run_id, "catalog_version": version, "open": len(snapshot.bid_numbers)},
        )


def _flag(value: bool | None) -> int | None:
    return None if value is None else int(value)
