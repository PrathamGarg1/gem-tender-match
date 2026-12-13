"""Anonymous analysis jobs: creation with abuse limits, batches, transient ranking, expiry.

Only bid numbers and score order are stored for a job. The query text and the
seller preferences are never written to the database or logs; the job token is
stored only as a keyed digest and returned exactly once.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from app.ai.bedrock import ModelError
from app.ai.extraction import run_extraction
from app.ai.ranking import (
    RANK_SYSTEM_PROMPT,
    RankCandidate,
    candidate_summary,
    check_eligibility,
    rank_user_prompt,
    validate_ranking,
)
from app.api.errors import ApiException, rate_limited
from app.api.models import (
    AnalysisCandidate,
    AnalysisJob,
    AnalysisJobStart,
    AnalysisJobStatus,
    BestThreeResponse,
    LabelledRequirement,
    RankedClaim,
    Recommendation,
    SearchRequest,
    SearchResponse,
    SellerPreferences,
)
from app.db.database import get_setting, iso, parse_iso, utcnow
from app.db.tenders import candidate_from_row
from app.jobs.detail import read_result
from app.jobs.leases import WorkQueue
from app.jobs.reads import TenderReadService
from app.jobs.states import RANKABLE_STATES, TERMINAL_STATES, ReadState, public_status
from app.privacy.crypto import new_job_token

if TYPE_CHECKING:
    from app.container import Container

log = logging.getLogger(__name__)

READ_KIND = "tender_read"
SEARCH_SCOPE = "search:analysis"
TOMBSTONE_DAYS = 7
EXPAND_RETRY_AFTER_S = 2
BATCH_NOT_READY_RETRY_S = 2


class JobService:
    def __init__(self, container: Container, reads: TenderReadService, queue: WorkQueue) -> None:
        self.c = container
        self.reads = reads
        self.queue = queue
        self._active_by_ip: dict[str, set[str]] = {}
        self._lock = threading.Lock()

    # Creation -----------------------------------------------------------------

    def _active_jobs_for(self, ip_key: str) -> int:
        with self._lock:
            ids = set(self._active_by_ip.get(ip_key, set()))
        if not ids:
            return 0
        placeholders = ",".join("?" * len(ids))
        with self.c.db.read() as conn:
            rows = conn.execute(
                f"SELECT job_id FROM analysis_jobs WHERE job_id IN ({placeholders}) "
                "AND status IN ('processing', 'batch_ready') AND expires_at > ?",
                (*ids, iso(utcnow())),
            ).fetchall()
        alive = {r["job_id"] for r in rows}
        with self._lock:
            self._active_by_ip[ip_key] = alive
            if not alive:
                del self._active_by_ip[ip_key]
        return len(alive)

    def _check_limits(self, ip_key: str) -> None:
        s = self.c.settings
        if self._active_jobs_for(ip_key) >= s.analysis_active_jobs_per_ip:
            raise rate_limited(
                "active_job_exists", 60, "An analysis is already running. Please wait for it to finish."
            )
        retry = self.c.limiters.analysis.check(ip_key, consume=False)
        if retry is not None:
            raise rate_limited("rate_limited", retry, "Too many analyses. Please try again later.")
        with self.c.db.read() as conn:
            queued = conn.execute(
                "SELECT COUNT(*) FROM analysis_jobs WHERE status = 'processing' AND expires_at > ?",
                (iso(utcnow()),),
            ).fetchone()[0]
        if queued >= s.analysis_queue_ceiling:
            raise rate_limited("queue_full", 60, "The service is busy. Please try again in a minute.")
        if self.reads.budget_exhausted():
            raise rate_limited(
                "daily_ai_budget_reached", 3600, "Analysis is paused for today. Please try again later."
            )

    def search_and_start(self, body: SearchRequest, idempotency_key: str, ip_key: str) -> SearchResponse:
        hasher = self.c.hasher
        key_digest = hasher.idempotency_key_digest(SEARCH_SCOPE, idempotency_key)
        request_digest = hasher.request_digest(
            SEARCH_SCOPE, {"query": body.query, "limit": body.limit, "start_analysis": True}
        )
        replay = self._idempotent_replay(key_digest, request_digest)
        if replay is not None:
            return replay

        self._check_limits(ip_key)
        result = self.c.search.search(body.query, body.limit)
        candidates = [candidate_from_row(h.row, h.hybrid_score, h.read_state) for h in result.hits]
        if not candidates:
            return SearchResponse(
                catalog_version=result.catalog_version,
                took_ms=result.took_ms,
                candidates=[],
                analysis_job=None,
            )

        s = self.c.settings
        now = utcnow()
        expires = now + timedelta(hours=s.job_ttl_hours)
        job_id = str(uuid.uuid4())
        token = new_job_token()
        batch_end = min(s.batch_size, len(candidates), s.max_candidates_per_job)
        with self.c.db.write() as conn:
            existing = conn.execute(
                "SELECT 1 FROM idempotency_keys WHERE endpoint_scope = ? AND key_digest = ? AND expires_at > ?",
                (SEARCH_SCOPE, key_digest, iso(now)),
            ).fetchone()
            if existing is not None:
                raise ApiException(
                    409, "idempotency_in_progress", "This request is already being processed.", retryable=True
                )
            conn.execute(
                "INSERT INTO analysis_jobs (job_id, job_token_digest, status, current_batch_start, current_batch_end, "
                "next_candidate_index, max_candidates, total_candidates, created_at, expires_at) "
                "VALUES (?, ?, 'processing', 1, ?, ?, 30, ?, ?, ?)",
                (
                    job_id,
                    hasher.job_token_digest(token),
                    batch_end,
                    batch_end + 1,
                    len(candidates),
                    iso(now),
                    iso(expires),
                ),
            )
            conn.executemany(
                "INSERT INTO analysis_job_candidates (job_id, bid_number, search_position, hybrid_score, state) "
                "VALUES (?, ?, ?, ?, ?)",
                [
                    (job_id, c.bid_number, n, c.hybrid_score, c.read_status.value)
                    for n, c in enumerate(candidates, 1)
                ],
            )
            conn.execute(
                "INSERT INTO idempotency_keys (key_digest, endpoint_scope, request_hmac_digest, status, "
                "result_reference, response_code, created_at, expires_at) VALUES (?, ?, ?, 'completed', ?, 200, ?, ?)",
                (key_digest, SEARCH_SCOPE, request_digest, job_id, iso(now), iso(expires)),
            )
        self.c.limiters.analysis.check(ip_key, consume=True)
        with self._lock:
            self._active_by_ip.setdefault(ip_key, set()).add(job_id)

        self._queue_batch(job_id, 1, batch_end)
        return SearchResponse(
            catalog_version=result.catalog_version,
            took_ms=result.took_ms,
            candidates=candidates,
            analysis_job=AnalysisJobStart(
                job_id=job_id,
                job_token=token,
                status="processing",
                batch_start=1,
                batch_end=batch_end,
                max_candidates=s.max_candidates_per_job,
            ),
        )

    def _idempotent_replay(self, key_digest: str, request_digest: str) -> SearchResponse | None:
        """Same key and same request: return the existing job with a fresh token (the old one is revoked)."""
        now = utcnow()
        with self.c.db.write() as conn:
            row = conn.execute(
                "SELECT * FROM idempotency_keys WHERE endpoint_scope = ? AND key_digest = ? AND expires_at > ?",
                (SEARCH_SCOPE, key_digest, iso(now)),
            ).fetchone()
            if row is None:
                return None
            if row["request_hmac_digest"] != request_digest:
                raise ApiException(
                    409, "idempotency_conflict", "Idempotency-Key reused for a different request."
                )
            job = conn.execute(
                "SELECT * FROM analysis_jobs WHERE job_id = ? AND status != 'expired'",
                (row["result_reference"],),
            ).fetchone()
            if job is None:
                raise ApiException(410, "job_expired", "This analysis has expired. Please search again.")
            token = new_job_token()
            conn.execute(
                "UPDATE analysis_jobs SET job_token_digest = ? WHERE job_id = ?",
                (self.c.hasher.job_token_digest(token), job["job_id"]),
            )
            rows = conn.execute(
                "SELECT c.hybrid_score, c.bid_number, t.*, r.state AS read_state FROM analysis_job_candidates c "
                "JOIN tenders t ON t.bid_number = c.bid_number LEFT JOIN tender_reads r ON r.bid_number = c.bid_number "
                "WHERE c.job_id = ? ORDER BY c.search_position",
                (job["job_id"],),
            ).fetchall()
            version = get_setting(conn, "catalog_version")
        return SearchResponse(
            catalog_version=int(version or 0),
            took_ms=0,
            candidates=[candidate_from_row(r, r["hybrid_score"], r["read_state"]) for r in rows],
            analysis_job=AnalysisJobStart(
                job_id=job["job_id"],
                job_token=token,
                status="processing",
                batch_start=job["current_batch_start"],
                batch_end=job["current_batch_end"],
                max_candidates=job["max_candidates"],
            ),
        )

    # Batches ------------------------------------------------------------------

    def _queue_batch(self, job_id: str, start: int, end: int) -> None:
        now = iso(utcnow())
        with self.c.db.read() as conn:
            rows = conn.execute(
                "SELECT c.bid_number, t.listing_revision FROM analysis_job_candidates c "
                "JOIN tenders t ON t.bid_number = c.bid_number "
                "WHERE c.job_id = ? AND c.search_position BETWEEN ? AND ? ORDER BY c.search_position",
                (job_id, start, end),
            ).fetchall()
        for row in rows:
            bid = row["bid_number"]
            if self.reads.is_fresh(bid):
                continue
            if self.queue.enqueue(READ_KIND, bid, priority=100 - start):
                self.reads.mark_queued(bid, row["listing_revision"])
        with self.c.db.write() as conn:
            conn.execute(
                "UPDATE analysis_job_candidates SET queued_at = ? WHERE job_id = ? AND search_position BETWEEN ? AND ?",
                (now, job_id, start, end),
            )
        self.refresh_job(job_id)

    def _candidate_states(self, conn: Any, job_id: str) -> list[Any]:
        return list(
            conn.execute(
                "SELECT c.bid_number, c.search_position, c.hybrid_score, c.state AS stored_state, c.ready_at, "
                "t.title, t.category, t.quantity, t.end_at, t.listing_revision AS current_revision, "
                "r.state AS read_state, r.listing_revision AS read_revision "
                "FROM analysis_job_candidates c JOIN tenders t ON t.bid_number = c.bid_number "
                "LEFT JOIN tender_reads r ON r.bid_number = c.bid_number "
                "WHERE c.job_id = ? ORDER BY c.search_position",
                (job_id,),
            ).fetchall()
        )

    @staticmethod
    def _terminal(row: Any) -> bool:
        return row["read_state"] in TERMINAL_STATES and row["read_revision"] == row["current_revision"]

    def refresh_job(self, job_id: str) -> bool:
        """Sync candidate states and move processing -> batch_ready when the batch is terminal. Returns True on change."""
        now = iso(utcnow())
        became_ready = False
        with self.c.db.write() as conn:
            job = conn.execute("SELECT * FROM analysis_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if job is None or job["status"] == "expired":
                return False
            rows = self._candidate_states(conn, job_id)
            changed = False
            for row in rows:
                state = public_status(row["read_state"]).value
                if row["read_state"] is not None and row["read_revision"] != row["current_revision"]:
                    state = "not_read"
                if state != row["stored_state"]:
                    changed = True
                    conn.execute(
                        "UPDATE analysis_job_candidates SET state = ?, ready_at = CASE WHEN ? THEN COALESCE(ready_at, ?) "
                        "ELSE ready_at END WHERE job_id = ? AND bid_number = ?",
                        (state, int(self._terminal(row)), now, job_id, row["bid_number"]),
                    )
            batch = [
                r
                for r in rows
                if job["current_batch_start"] <= r["search_position"] <= job["current_batch_end"]
            ]
            if job["status"] == "processing" and batch and all(self._terminal(r) for r in batch):
                conn.execute("UPDATE analysis_jobs SET status = 'batch_ready' WHERE job_id = ?", (job_id,))
                changed = became_ready = True
            if changed:
                conn.execute("UPDATE analysis_jobs SET event_seq = event_seq + 1 WHERE job_id = ?", (job_id,))
        if became_ready:
            log.info("analysis batch ready", extra={"job_id": job_id})
            notifications = self.c.notifications
            if notifications is not None:
                try:
                    notifications.batch_ready(job_id)
                except Exception:
                    log.warning("batch ready notification failed", extra={"job_id": job_id})
        return changed

    def jobs_for_bid(self, bid_number: str) -> list[str]:
        with self.c.db.read() as conn:
            rows = conn.execute(
                "SELECT DISTINCT c.job_id FROM analysis_job_candidates c JOIN analysis_jobs j ON j.job_id = c.job_id "
                "WHERE c.bid_number = ? AND j.status IN ('processing', 'batch_ready')",
                (bid_number,),
            ).fetchall()
        return [r["job_id"] for r in rows]

    async def on_read_state(self, bid_number: str, _state: ReadState) -> None:
        for job_id in self.jobs_for_bid(bid_number):
            self.refresh_job(job_id)

    # Access -------------------------------------------------------------------

    def authorize(self, job_id: str, token: str | None) -> Any:
        with self.c.db.read() as conn:
            job = conn.execute("SELECT * FROM analysis_jobs WHERE job_id = ?", (job_id,)).fetchone()
        if job is None:
            raise ApiException(404, "job_not_found", "Analysis not found.")
        if job["status"] == "expired" or parse_iso(job["expires_at"]) <= utcnow():
            raise ApiException(410, "job_expired", "This analysis has expired. Please search again.")
        if not token or not self.c.hasher.verify_job_token(token, job["job_token_digest"]):
            raise ApiException(404, "job_not_found", "Analysis not found.")
        return job

    def job_state(self, job_id: str, token: str | None) -> AnalysisJob:
        self.authorize(job_id, token)
        return self.snapshot(job_id)

    def snapshot(self, job_id: str) -> AnalysisJob:
        with self.c.db.read() as conn:
            job = conn.execute("SELECT * FROM analysis_jobs WHERE job_id = ?", (job_id,)).fetchone()
            rows = self._candidate_states(conn, job_id)
        start, end = job["current_batch_start"], job["current_batch_end"]
        processed = [r for r in rows if r["search_position"] <= end and self._terminal(r)]
        return AnalysisJob(
            job_id=job_id,
            status=AnalysisJobStatus(job["status"]),
            batch_start=start,
            batch_end=end,
            ready_count=sum(1 for r in processed if r["read_state"] in RANKABLE_STATES),
            processed_count=len(processed),
            max_candidates=job["max_candidates"],
            total_candidates=job["total_candidates"],
            expires_at=parse_iso(job["expires_at"]),
            candidates=[
                AnalysisCandidate(
                    bid_number=r["bid_number"],
                    search_position=r["search_position"],
                    hybrid_score=r["hybrid_score"],
                    title=r["title"],
                    state=public_status(
                        r["read_state"] if r["read_revision"] == r["current_revision"] else None
                    ),
                    in_current_batch=start <= r["search_position"] <= end,
                )
                for r in rows
            ],
        )

    def event_seq(self, job_id: str) -> tuple[int, str] | None:
        with self.c.db.read() as conn:
            row = conn.execute(
                "SELECT event_seq, status, expires_at FROM analysis_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        if row is None:
            return None
        status = "expired" if parse_iso(row["expires_at"]) <= utcnow() else row["status"]
        return int(row["event_seq"]), status

    # Ranking ------------------------------------------------------------------

    def _consume_rank_call(self, job_id: str) -> None:
        now = utcnow()
        limit = self.c.settings.rank_calls_per_hour_per_job
        with self.c.db.write() as conn:
            job = conn.execute(
                "SELECT rank_window_start, rank_calls_in_window FROM analysis_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            start = parse_iso(job["rank_window_start"]) if job["rank_window_start"] else None
            if start is None or now - start >= timedelta(hours=1):
                conn.execute(
                    "UPDATE analysis_jobs SET rank_window_start = ?, rank_calls_in_window = 1 WHERE job_id = ?",
                    (iso(now), job_id),
                )
                return
            if job["rank_calls_in_window"] >= limit:
                retry = int((start + timedelta(hours=1) - now).total_seconds()) + 1
                raise rate_limited("rate_limited", retry, "Too many ranking requests for this analysis.")
            conn.execute(
                "UPDATE analysis_jobs SET rank_calls_in_window = rank_calls_in_window + 1 WHERE job_id = ?",
                (job_id,),
            )

    def _rank_candidates(self, job_id: str, end: int) -> list[RankCandidate]:
        with self.c.db.read() as conn:
            rows = conn.execute(
                "SELECT c.bid_number, c.search_position, c.hybrid_score, t.title, t.category, t.quantity, t.end_at, "
                "t.listing_revision AS current_revision, r.* FROM analysis_job_candidates c "
                "JOIN tenders t ON t.bid_number = c.bid_number JOIN tender_reads r ON r.bid_number = c.bid_number "
                "WHERE c.job_id = ? AND c.search_position <= ? ORDER BY c.search_position",
                (job_id, end),
            ).fetchall()
        out = []
        for row in rows:
            if row["state"] not in RANKABLE_STATES or row["listing_revision"] != row["current_revision"]:
                continue
            out.append(
                RankCandidate(
                    bid_number=row["bid_number"],
                    title=row["title"],
                    category=row["category"],
                    quantity=row["quantity"],
                    end_at=row["end_at"],
                    search_position=row["search_position"],
                    hybrid_score=row["hybrid_score"],
                    state=row["state"],
                    result=read_result(row),
                )
            )
        return out

    async def rank(self, job_id: str, token: str | None, prefs: SellerPreferences) -> BestThreeResponse:
        job = self.authorize(job_id, token)
        if job["status"] == "processing":
            raise rate_limited(
                "batch_not_ready", BATCH_NOT_READY_RETRY_S, "The analysis batch is still running.", status=409
            )
        self._consume_rank_call(job_id)
        end = job["current_batch_end"]
        candidates = self._rank_candidates(job_id, end)
        processed = self.snapshot(job_id).processed_count

        eligibility = {c.bid_number: check_eligibility(c, prefs) for c in candidates}
        eligible = [c for c in candidates if eligibility[c.bid_number].eligible]
        ranked: list[Recommendation] = []
        if eligible:
            ranked = await self._model_rank(eligible, eligibility, prefs)

        strong = sum(1 for r in ranked if r.strong_match)
        total = job["total_candidates"]
        cap = min(job["max_candidates"], total)
        if strong < 3 and end < cap:
            expanded = self._expand(job_id, end, cap)
            if expanded is not None:
                return BestThreeResponse(
                    status="expanding",
                    best_three=ranked,
                    processed_candidates=processed,
                    next_batch_start=expanded[0],
                    next_batch_end=expanded[1],
                    retry_after_seconds=EXPAND_RETRY_AFTER_S,
                )
        with self.c.db.write() as conn:
            conn.execute(
                "UPDATE analysis_jobs SET status = 'complete', completed_at = COALESCE(completed_at, ?), "
                "event_seq = event_seq + 1 WHERE job_id = ? AND status = 'batch_ready'",
                (iso(utcnow()), job_id),
            )
        return BestThreeResponse(
            status="complete",
            best_three=ranked,
            processed_candidates=processed,
            more_candidates_available=total > end,
        )

    def _expand(self, job_id: str, end: int, cap: int) -> tuple[int, int] | None:
        """Atomically move to the next batch. Only one concurrent caller wins."""
        start, new_end = end + 1, min(end + self.c.settings.batch_size, cap)
        with self.c.db.write() as conn:
            cur = conn.execute(
                "UPDATE analysis_jobs SET status = 'processing', current_batch_start = ?, current_batch_end = ?, "
                "next_candidate_index = ?, event_seq = event_seq + 1 "
                "WHERE job_id = ? AND current_batch_end = ? AND status = 'batch_ready'",
                (start, new_end, new_end + 1, job_id, end),
            )
            won = cur.rowcount == 1
        if not won:
            return None
        self._queue_batch(job_id, start, new_end)
        return start, new_end

    async def _model_rank(
        self, eligible: list[RankCandidate], eligibility: dict[str, Any], prefs: SellerPreferences
    ) -> list[Recommendation]:
        if self.c.model is None:
            raise ApiException(
                503,
                "ranking_unavailable",
                "Ranking is not available right now.",
                retryable=True,
                retry_after_seconds=30,
            )
        if self.reads.budget_exhausted():
            raise rate_limited(
                "daily_ai_budget_reached", 3600, "Analysis is paused for today. Please try again later."
            )
        summaries = {c.bid_number: candidate_summary(c, eligibility[c.bid_number]) for c in eligible}
        prompt = rank_user_prompt(prefs, list(summaries.values()))
        try:
            run = await run_extraction(
                self.c.model, RANK_SYSTEM_PROMPT, prompt, self.c.settings.bedrock_rank_max_tokens
            )
        except ModelError as exc:
            raise ApiException(
                503,
                "ranking_unavailable",
                "Ranking is temporarily unavailable.",
                retryable=True,
                retry_after_seconds=5,
            ) from exc
        self.reads.record_usage(run)
        if run.raw is None:
            raise ApiException(
                503,
                "ranking_unavailable",
                "Ranking is temporarily unavailable.",
                retryable=True,
                retry_after_seconds=5,
            )
        by_bid = {c.bid_number: c for c in eligible}
        entries = validate_ranking(
            run.raw, by_bid, summaries, eligibility, prefs, self.c.settings.strong_match_min_score
        )
        return [self._recommendation(by_bid[e.bid_number], e) for e in entries]

    @staticmethod
    def _recommendation(candidate: RankCandidate, entry: Any) -> Recommendation:
        rules = candidate.rules

        def req(*keys: str) -> LabelledRequirement | None:
            for key in keys:
                rule = rules.get(key)
                if rule is not None and rule["status"] != "absent":
                    return LabelledRequirement(**rule)
            return None

        return Recommendation(
            bid_number=candidate.bid_number,
            title=candidate.title,
            fit_score=entry.fit_score,
            strong_match=entry.strong_match,
            headline=entry.headline,
            why=entry.why,
            blockers=entry.blockers,
            cautions=entry.cautions,
            evidence_ids=entry.evidence_ids,
            end_at=parse_iso(candidate.end_at) if candidate.end_at else None,
            emd=req("emd_amount", "emd_required"),
            epbg=req("epbg_percentage", "epbg_required"),
            startup_relaxation=req(
                "startup_relaxation", "startup_relaxation_turnover", "startup_relaxation_experience"
            ),
            mse_relaxation=req("mse_relaxation", "mse_relaxation_turnover", "mse_relaxation_experience"),
            warnings=candidate.warnings,
            claims=[RankedClaim(kind=c.kind, text=c.text, evidence_ids=c.evidence_ids) for c in entry.claims],
        )

    # Retention ----------------------------------------------------------------

    def expire(self, now: datetime | None = None) -> int:
        """Expire jobs: delete candidates, token digest, push links and idempotency rows; keep a 410 tombstone."""
        now_dt = now or utcnow()
        now_s = iso(now_dt)
        with self.c.db.write() as conn:
            rows = conn.execute(
                "SELECT job_id FROM analysis_jobs WHERE expires_at <= ? AND status != 'expired'", (now_s,)
            ).fetchall()
            ids = [r["job_id"] for r in rows]
            for job_id in ids:
                conn.execute("DELETE FROM analysis_job_candidates WHERE job_id = ?", (job_id,))
                conn.execute("DELETE FROM job_push_targets WHERE job_id = ?", (job_id,))
                conn.execute(
                    "DELETE FROM idempotency_keys WHERE endpoint_scope = ? AND result_reference = ?",
                    (SEARCH_SCOPE, job_id),
                )
                conn.execute(
                    "UPDATE analysis_jobs SET status = 'expired', job_token_digest = '', rank_window_start = NULL, "
                    "rank_calls_in_window = 0 WHERE job_id = ?",
                    (job_id,),
                )
            conn.execute(
                "DELETE FROM analysis_jobs WHERE status = 'expired' AND expires_at <= ?",
                (iso(now_dt - timedelta(days=TOMBSTONE_DAYS)),),
            )
            conn.execute("DELETE FROM idempotency_keys WHERE expires_at <= ?", (now_s,))
        if ids:
            log.info("analysis jobs expired", extra={"count": len(ids)})
        return len(ids)

    def pending_jobs(self) -> list[str]:
        with self.c.db.read() as conn:
            rows = conn.execute("SELECT job_id FROM analysis_jobs WHERE status = 'processing'").fetchall()
        return [r["job_id"] for r in rows]


def job_event_payload(job: AnalysisJob) -> str:
    return json.dumps(job.model_dump(mode="json"), separators=(",", ":"))
