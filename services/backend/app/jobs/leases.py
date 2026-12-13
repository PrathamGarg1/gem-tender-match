"""Durable work queue on the work_leases table.

One row per unit of work (``tender_read:{bid}``). Claiming sets an owner and a
lease deadline; a heartbeat extends it. Rows whose lease expired (crash,
restart) return to pending. Retries are scheduled with next_attempt_at.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.db.database import Database, iso, utcnow


@dataclass
class Lease:
    work_key: str
    kind: str
    subject: str
    attempt_count: int


def work_key(kind: str, subject: str) -> str:
    return f"{kind}:{subject}"


class WorkQueue:
    def __init__(self, db: Database, lease_seconds: int) -> None:
        self.db = db
        self.lease_seconds = lease_seconds

    def enqueue(self, kind: str, subject: str, *, priority: int = 0, now: datetime | None = None) -> bool:
        """Queue work unless it is already pending or leased. Returns True when newly queued."""
        now_s = iso(now or utcnow())
        key = work_key(kind, subject)
        with self.db.write() as conn:
            row = conn.execute("SELECT status FROM work_leases WHERE work_key = ?", (key,)).fetchone()
            if row is not None and row["status"] in ("pending", "leased"):
                conn.execute(
                    "UPDATE work_leases SET priority = MAX(priority, ?), updated_at = ? WHERE work_key = ?",
                    (priority, now_s, key),
                )
                return False
            conn.execute(
                "INSERT INTO work_leases (work_key, kind, subject, status, priority, owner, lease_until, "
                "heartbeat_at, attempt_count, next_attempt_at, last_error_code, created_at, updated_at) "
                "VALUES (?, ?, ?, 'pending', ?, NULL, NULL, NULL, 0, ?, NULL, ?, ?) "
                "ON CONFLICT(work_key) DO UPDATE SET status = 'pending', priority = excluded.priority, owner = NULL, "
                "lease_until = NULL, heartbeat_at = NULL, attempt_count = 0, next_attempt_at = excluded.next_attempt_at, "
                "last_error_code = NULL, updated_at = excluded.updated_at",
                (key, kind, subject, priority, now_s, now_s, now_s),
            )
            return True

    def claim(self, owner: str, limit: int, *, now: datetime | None = None) -> list[Lease]:
        if limit <= 0:
            return []
        now_dt = now or utcnow()
        now_s = iso(now_dt)
        until = iso(now_dt + timedelta(seconds=self.lease_seconds))
        with self.db.write() as conn:
            rows = conn.execute(
                "SELECT work_key, kind, subject, attempt_count FROM work_leases "
                "WHERE status = 'pending' AND kind != 'catalog' AND next_attempt_at <= ? ORDER BY priority DESC, next_attempt_at, created_at "
                "LIMIT ?",
                (now_s, limit),
            ).fetchall()
            leases = []
            for row in rows:
                conn.execute(
                    "UPDATE work_leases SET status = 'leased', owner = ?, lease_until = ?, heartbeat_at = ?, "
                    "attempt_count = attempt_count + 1, updated_at = ? WHERE work_key = ?",
                    (owner, until, now_s, now_s, row["work_key"]),
                )
                leases.append(Lease(row["work_key"], row["kind"], row["subject"], row["attempt_count"] + 1))
            return leases

    def heartbeat(self, key: str, owner: str, *, now: datetime | None = None) -> bool:
        now_dt = now or utcnow()
        with self.db.write() as conn:
            cur = conn.execute(
                "UPDATE work_leases SET lease_until = ?, heartbeat_at = ?, updated_at = ? "
                "WHERE work_key = ? AND owner = ? AND status = 'leased'",
                (iso(now_dt + timedelta(seconds=self.lease_seconds)), iso(now_dt), iso(now_dt), key, owner),
            )
            return cur.rowcount == 1

    def complete(self, key: str, owner: str) -> None:
        now = iso(utcnow())
        with self.db.write() as conn:
            conn.execute(
                "UPDATE work_leases SET status = 'done', owner = NULL, lease_until = NULL, last_error_code = NULL, "
                "updated_at = ? WHERE work_key = ? AND owner = ?",
                (now, key, owner),
            )

    def retry_later(self, key: str, owner: str, delay_s: float, code: str) -> None:
        now = utcnow()
        with self.db.write() as conn:
            conn.execute(
                "UPDATE work_leases SET status = 'pending', owner = NULL, lease_until = NULL, last_error_code = ?, "
                "next_attempt_at = ?, updated_at = ? WHERE work_key = ? AND owner = ?",
                (code, iso(now + timedelta(seconds=delay_s)), iso(now), key, owner),
            )

    def fail(self, key: str, owner: str, code: str) -> None:
        with self.db.write() as conn:
            conn.execute(
                "UPDATE work_leases SET status = 'failed', owner = NULL, lease_until = NULL, last_error_code = ?, "
                "updated_at = ? WHERE work_key = ? AND owner = ?",
                (code, iso(utcnow()), key, owner),
            )

    def reclaim(self, *, now: datetime | None = None, all_leased: bool = False) -> int:
        """Return expired (or, at startup, all) leased rows to pending. Attempt counts are kept."""
        now_s = iso(now or utcnow())
        with self.db.write() as conn:
            if all_leased:
                cur = conn.execute(
                    "UPDATE work_leases SET status = 'pending', owner = NULL, lease_until = NULL, updated_at = ? "
                    "WHERE status = 'leased' AND kind != 'catalog'",
                    (now_s,),
                )
            else:
                cur = conn.execute(
                    "UPDATE work_leases SET status = 'pending', owner = NULL, lease_until = NULL, updated_at = ? "
                    "WHERE status = 'leased' AND kind != 'catalog' AND lease_until < ?",
                    (now_s, now_s),
                )
            return cur.rowcount

    def active_count(self) -> int:
        with self.db.read() as conn:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM work_leases WHERE status = 'leased' AND kind != 'catalog'"
                ).fetchone()[0]
            )

    def purge_finished(self, older_than: datetime) -> int:
        with self.db.write() as conn:
            cur = conn.execute(
                "DELETE FROM work_leases WHERE status IN ('done', 'failed') AND updated_at < ? AND kind != 'catalog'",
                (iso(older_than),),
            )
            return cur.rowcount
