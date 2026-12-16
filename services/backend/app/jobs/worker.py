"""In-process durable worker: leases tender reads, heartbeats, retries, recovery and retention.

Runs inside the single Uvicorn process. Work survives restarts through the
work_leases table: on startup every lease left by a previous process returns
to pending, and each read stage is idempotent.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
import uuid
from datetime import timedelta
from typing import TYPE_CHECKING

from app.catalog.incremental import update_listings
from app.db.database import iso, utcnow
from app.documents.reader import ReadError
from app.gem.http import FetchError
from app.jobs.leases import Lease, WorkQueue
from app.jobs.states import ReadState

if TYPE_CHECKING:
    from app.container import Container
    from app.jobs.service import JobService

log = logging.getLogger(__name__)

MAINTENANCE_INTERVAL_S = 60.0


class Worker:
    def __init__(self, container: Container, jobs: JobService, queue: WorkQueue) -> None:
        self.c = container
        self.jobs = jobs
        self.queue = queue
        self.owner = f"worker-{uuid.uuid4().hex[:12]}"
        self._loop_task: asyncio.Task[None] | None = None
        self._running: dict[str, asyncio.Task[None]] = {}
        self._stopping = asyncio.Event()
        self._last_maintenance = 0.0
        self._next_incremental = 0.0
        self._incremental: asyncio.Task[None] | None = None

    @property
    def concurrency(self) -> int:
        return self.c.settings.active_tender_read_ceiling

    async def start(self) -> None:
        self.recover()
        self._stopping.clear()
        self._loop_task = asyncio.create_task(self._loop(), name="worker-loop")

    def recover(self) -> None:
        """Startup recovery: release leases from a previous process and re-evaluate open jobs."""
        released = self.queue.reclaim(all_leased=True)
        if released:
            log.info("reclaimed leases after restart", extra={"count": released})
        self.jobs.reconcile_pending_jobs()

    async def stop(self, timeout: float = 10.0) -> None:
        self._stopping.set()
        if self._loop_task is not None:
            self._loop_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._loop_task
        if self._incremental is not None:
            self._incremental.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._incremental
        tasks = list(self._running.values())
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=timeout)
            for task in pending:
                task.cancel()
            for task in pending:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        # Leases of cancelled reads are released so the next process starts them immediately.
        self.queue.reclaim(all_leased=True)

    async def _loop(self) -> None:
        interval = self.c.settings.worker_poll_interval_s
        while not self._stopping.is_set():
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("worker iteration failed")
            await asyncio.sleep(interval)

    async def run_once(self) -> int:
        loop = asyncio.get_running_loop()
        if loop.time() - self._last_maintenance >= MAINTENANCE_INTERVAL_S:
            self._last_maintenance = loop.time()
            self.maintenance()
            if self.c.notifications is not None:
                try:
                    await asyncio.to_thread(self.c.notifications.purge_expired)
                except Exception:
                    log.warning("push target purge failed")
        self.queue.reclaim()
        notifications = self.c.notifications
        if notifications is not None:
            try:
                await notifications.deliver_due()
            except Exception:
                log.warning("push delivery pass failed")
        free = self.concurrency - len(self._running)
        leases = self.queue.claim(self.owner, free)
        for lease in leases:
            task = asyncio.create_task(self.process(lease), name=f"read-{lease.work_key}")
            self._running[lease.work_key] = task
            task.add_done_callback(functools.partial(self._forget, lease.work_key))
        return len(leases)

    def _forget(self, key: str, _task: asyncio.Task[None]) -> None:
        self._running.pop(key, None)

    def maintenance(self) -> None:
        self.jobs.expire()
        self.jobs.reconcile_pending_jobs()
        if self.c.catalog is not None:
            try:
                if not self.c.catalog.refresh_if_due():
                    self._schedule_incremental()
            except Exception:
                log.exception("daily catalog refresh could not start")
        self.queue.purge_finished(utcnow() - timedelta(days=7))
        if self.c.metrics is not None:
            self.c.metrics.emit()

    def _schedule_incremental(self) -> None:
        minutes = self.c.settings.catalog_incremental_minutes
        if not minutes or self.c.settings.daily_refresh_hour_ist is None:
            return
        now = asyncio.get_running_loop().time()
        if now < self._next_incremental or (self._incremental and not self._incremental.done()):
            return
        self._next_incremental = now + minutes * 60
        self._incremental = asyncio.create_task(self._update_catalog(), name="catalog-updates")

    async def _update_catalog(self) -> None:
        try:
            await update_listings(self.c, utcnow())
        except FetchError as exc:
            log.warning("incremental GeM fetch failed", extra={"error_code": exc.code})
            if exc.retry_after:
                self._next_incremental = max(
                    self._next_incremental, asyncio.get_running_loop().time() + exc.retry_after
                )
        except Exception:
            log.exception("incremental catalog update failed, keeping previous generation")

    async def drain(self, timeout: float = 30.0) -> None:
        """Test helper: run until no work is pending or running."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            claimed = await self.run_once()
            if self._running:
                await asyncio.wait(list(self._running.values()), timeout=deadline - loop.time())
                continue
            if not claimed:
                return
        raise TimeoutError("worker did not drain")

    async def _heartbeat(self, key: str) -> None:
        period = max(1.0, self.c.settings.lease_seconds / 3)
        while True:
            await asyncio.sleep(period)
            self.queue.heartbeat(key, self.owner)

    async def process(self, lease: Lease) -> None:
        reads = self.c.reads
        assert reads is not None
        heartbeat = asyncio.create_task(self._heartbeat(lease.work_key))
        bid = lease.subject
        try:
            await reads.read(bid)
            self.queue.complete(lease.work_key, self.owner)
        except ReadError as exc:
            await self._handle_failure(lease, exc.code, exc.retryable)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("tender read crashed", extra={"bid_number": bid})
            await self._handle_failure(lease, "internal_error", True)
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat
        await self.jobs.on_read_state(bid, ReadState.READY)

    async def _handle_failure(self, lease: Lease, code: str, retryable: bool) -> None:
        reads = self.c.reads
        assert reads is not None
        delays = self.c.settings.retry_delays
        if retryable and lease.attempt_count <= len(delays):
            delay = delays[lease.attempt_count - 1]
            log.info(
                "tender read retry scheduled",
                extra={"bid_number": lease.subject, "error_code": code, "attempt": lease.attempt_count},
            )
            with self.c.db.write() as conn:
                conn.execute(
                    "UPDATE tender_reads SET state = ?, error_code = ?, updated_at = ? WHERE bid_number = ?",
                    (ReadState.RETRYING.value, code, iso(utcnow()), lease.subject),
                )
            self.queue.retry_later(lease.work_key, self.owner, delay, code)
            return
        log.warning("tender read failed", extra={"bid_number": lease.subject, "error_code": code})
        await reads.fail(lease.subject, code)
        self.queue.fail(lease.work_key, self.owner, code)
