-- The original column had CHECK (max_candidates = 30). Replacing only that
-- column preserves job tokens, candidate rows, push links and foreign keys.
-- In-flight jobs retain their original limit. New jobs can cover the whole list.
ALTER TABLE analysis_jobs DROP COLUMN max_candidates;
ALTER TABLE analysis_jobs ADD COLUMN max_candidates INTEGER NOT NULL DEFAULT 50 CHECK (max_candidates BETWEEN 1 AND 50);
UPDATE analysis_jobs SET max_candidates = 30;
