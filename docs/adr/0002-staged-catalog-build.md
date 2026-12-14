# ADR 0002: Staged, resumable catalog builds with atomic version switch

Status: accepted

## Context

A full walk of roughly 50,000 open tenders at 10 rows per page takes 40 to 60 minutes under the bidplus limiter. Search must keep serving the previous index during the walk and after a failure.

## Decision

1. The walk fetches list pages concurrently and writes each page's normalized rows to `catalog_run_rows` in the same transaction as the checkpoint in `catalog_runs.checkpoint_json`. The checkpoint is a watermark (every page up to it is done) plus the finished pages above it, because pages finish out of order.
2. After a complete walk, the diff against `tenders` determines new, changed and closed rows. Only new or changed title/category inputs are embedded (all open rows for a full rebuild) into `catalog_run_embeddings`, also resumable.
3. A new matrix is assembled and validated (float32, 384 dimensions, unit norm, finite, one row per open bid, no duplicates). Its manifest and `vectors.npz` are written to `search-index/{catalog_version}/`.
4. One SQLite transaction upserts tenders, marks unseen bids closed, updates embeddings and FTS rows and increments `catalog_version`.
5. The in-memory snapshot is swapped by a single reference assignment.

If any step fails, the run is marked failed and the served tables and matrix are unchanged. An interrupted or cancelled run can be resumed from its checkpoint within `CATALOG_RESUME_MAX_AGE_HOURS` (default 24).

## Consequences

Extra disk use for staging rows during a run (deleted on success). The existing worker starts the daily refresh at or after 05:00 IST in production. The dashboard still supports manual refresh and recovery.
