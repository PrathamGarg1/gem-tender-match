-- Initial schema. Only tender data is persistent application data.
-- There is intentionally no users, seller_profiles, saved_searches or search_history table.

CREATE TABLE app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE tenders (
    bid_number TEXT PRIMARY KEY,
    b_id TEXT,
    parent_b_id TEXT,
    title TEXT NOT NULL,
    category TEXT,
    quantity INTEGER,
    ministry TEXT,
    department TEXT,
    end_at TEXT,
    goods INTEGER,
    custom_item INTEGER,
    high_value INTEGER,
    is_open INTEGER NOT NULL DEFAULT 1,
    listing_revision TEXT NOT NULL,
    catalog_version INTEGER NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX tenders_open_end ON tenders (is_open, end_at);
CREATE INDEX tenders_open_first_seen ON tenders (is_open, first_seen_at);

-- External-content-free FTS table; rows are maintained by the catalog build.
CREATE VIRTUAL TABLE tender_fts USING fts5(
    bid_number UNINDEXED,
    title,
    category,
    tokenize = "unicode61 remove_diacritics 2"
);

CREATE TABLE embeddings (
    bid_number TEXT PRIMARY KEY REFERENCES tenders (bid_number) ON DELETE CASCADE,
    model_id TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    vector BLOB NOT NULL,
    input_text TEXT NOT NULL,
    catalog_version INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE catalog_runs (
    run_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL CHECK (mode IN ('refresh', 'rebuild')),
    status TEXT NOT NULL CHECK (status IN ('running', 'cancelling', 'cancelled', 'interrupted', 'failed', 'succeeded')),
    phase TEXT NOT NULL DEFAULT 'walk',
    page INTEGER NOT NULL DEFAULT 0,
    total_pages INTEGER,
    num_found INTEGER,
    seen INTEGER NOT NULL DEFAULT 0,
    new_count INTEGER NOT NULL DEFAULT 0,
    changed_count INTEGER NOT NULL DEFAULT 0,
    closed_count INTEGER NOT NULL DEFAULT 0,
    embedded_count INTEGER NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0,
    schema_error_count INTEGER NOT NULL DEFAULT 0,
    checkpoint_json TEXT NOT NULL DEFAULT '{}',
    error_code TEXT,
    target_catalog_version INTEGER,
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX catalog_runs_started ON catalog_runs (started_at);

-- Rows seen during a walk. Staged so a failed run never touches the served catalog.
CREATE TABLE catalog_run_rows (
    run_id TEXT NOT NULL REFERENCES catalog_runs (run_id) ON DELETE CASCADE,
    bid_number TEXT NOT NULL,
    row_json TEXT NOT NULL,
    listing_revision TEXT NOT NULL,
    page INTEGER NOT NULL,
    PRIMARY KEY (run_id, bid_number)
);

CREATE TABLE catalog_run_embeddings (
    run_id TEXT NOT NULL REFERENCES catalog_runs (run_id) ON DELETE CASCADE,
    bid_number TEXT NOT NULL,
    vector BLOB NOT NULL,
    input_text TEXT NOT NULL,
    PRIMARY KEY (run_id, bid_number)
);

CREATE TABLE tender_files (
    file_id TEXT PRIMARY KEY,
    bid_number TEXT NOT NULL,
    listing_revision TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('main', 'attachment')),
    position INTEGER NOT NULL,
    original_url TEXT NOT NULL,
    exact_url TEXT NOT NULL,
    source_page INTEGER,
    file_name TEXT,
    file_type TEXT,
    s3_text_key TEXT,
    page_or_sheet_count INTEGER,
    native_text_units INTEGER,
    ocr_units INTEGER,
    ocr_failed_units INTEGER,
    status TEXT NOT NULL,
    ocr_incomplete INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    fetched_at TEXT,
    checked_at TEXT,
    http_etag TEXT,
    last_modified TEXT,
    UNIQUE (bid_number, listing_revision, exact_url)
);

CREATE TABLE tender_reads (
    bid_number TEXT PRIMARY KEY,
    listing_revision TEXT NOT NULL,
    state TEXT NOT NULL,
    rules_json TEXT,
    ai_json TEXT,
    ai_pending_json TEXT,
    boq_json TEXT,
    evidence_json TEXT,
    warnings_json TEXT,
    model_id TEXT,
    model_version TEXT,
    model_input_truncated INTEGER NOT NULL DEFAULT 0,
    ocr_incomplete INTEGER NOT NULL DEFAULT 0,
    attachments_expected INTEGER,
    attachments_read INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    duration_ms INTEGER,
    completed_at TEXT,
    checked_at TEXT,
    error_code TEXT,
    -- The last complete result stays visible as stale while a replacement runs.
    previous_result_json TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE analysis_jobs (
    job_id TEXT PRIMARY KEY,
    job_token_digest TEXT NOT NULL,
    status TEXT NOT NULL,
    current_batch_start INTEGER NOT NULL,
    current_batch_end INTEGER NOT NULL,
    next_candidate_index INTEGER NOT NULL,
    max_candidates INTEGER NOT NULL DEFAULT 30 CHECK (max_candidates = 30),
    total_candidates INTEGER NOT NULL,
    rank_window_start TEXT,
    rank_calls_in_window INTEGER NOT NULL DEFAULT 0,
    event_seq INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX analysis_jobs_expires ON analysis_jobs (expires_at);
CREATE INDEX analysis_jobs_status ON analysis_jobs (status);

CREATE TABLE analysis_job_candidates (
    job_id TEXT NOT NULL REFERENCES analysis_jobs (job_id) ON DELETE CASCADE,
    bid_number TEXT NOT NULL,
    search_position INTEGER NOT NULL CHECK (search_position BETWEEN 1 AND 50),
    hybrid_score REAL NOT NULL,
    state TEXT NOT NULL,
    queued_at TEXT,
    ready_at TEXT,
    UNIQUE (job_id, bid_number),
    UNIQUE (job_id, search_position)
);

CREATE TABLE work_leases (
    work_key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    subject TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'leased', 'done', 'failed')),
    priority INTEGER NOT NULL DEFAULT 0,
    owner TEXT,
    lease_until TEXT,
    heartbeat_at TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT NOT NULL,
    last_error_code TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX work_leases_ready ON work_leases (status, next_attempt_at, priority);

CREATE TABLE push_targets (
    target_id TEXT PRIMARY KEY,
    platform TEXT NOT NULL CHECK (platform IN ('android', 'ios', 'ios_sandbox')),
    token_hmac TEXT NOT NULL UNIQUE,
    sns_endpoint_arn TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_reconciled_at TEXT
);

CREATE TABLE job_push_targets (
    job_id TEXT NOT NULL REFERENCES analysis_jobs (job_id) ON DELETE CASCADE,
    target_id TEXT NOT NULL REFERENCES push_targets (target_id) ON DELETE CASCADE,
    notified_at TEXT,
    PRIMARY KEY (job_id, target_id)
);

CREATE TABLE idempotency_keys (
    key_digest TEXT NOT NULL,
    endpoint_scope TEXT NOT NULL,
    request_hmac_digest TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('in_progress', 'completed')),
    result_reference TEXT,
    response_code INTEGER,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    PRIMARY KEY (endpoint_scope, key_digest)
);
CREATE INDEX idempotency_expires ON idempotency_keys (expires_at);

-- Daily AI token counters persist across restarts so cost limits survive a crash.
CREATE TABLE ai_usage_daily (
    day TEXT PRIMARY KEY,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    calls INTEGER NOT NULL DEFAULT 0
);
