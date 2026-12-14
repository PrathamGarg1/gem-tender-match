-- NULL on legacy rows. Rediscover links once on the next read, since an interrupted
-- older worker could cache the main PDF before it had recorded all its attachments.
ALTER TABLE tender_files ADD COLUMN manifest_count INTEGER;
ALTER TABLE tender_files ADD COLUMN content_bytes INTEGER;
ALTER TABLE tender_files ADD COLUMN table_row_count INTEGER;
