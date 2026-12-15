# Privacy and deletion

The public policy is served by `services/backend/app/api/routes/public.py` at `/privacy`. Sellers need no account. The deployed administrator uses a separate Cognito login.

## Device behaviour

| Data | Storage and removal |
| --- | --- |
| Search history and default business profile | Up to eight searches and one saved profile in device secure storage. **Delete my data** clears them |
| Jobs | Up to five records with a private token, query, answer snapshot and expiry. Expired, evicted or deleted jobs lose their local access keys |
| Matches | In-memory cache for the current app session, cleared at deletion. On resume a status check removes revised and closed bids |
| Notification registration | Job references, platform and registration time. The phone does not persist a copy of the native notification token in this store |
| Seller web app | Session data stays in tab memory. Reloading clears the history, profile and analysis keys. Browser push is disabled |

## Server behaviour

| Data | Processing and retention |
| --- | --- |
| Search words | Used in memory during retrieval. When the seller confirms the new shortlist form the phone includes the search words again for comparison by Bedrock in us-east-1. Older saved jobs omit them. An analysis retry key and request are stored as keyed digests |
| Seller answers | Used only during ranking. Bedrock in us-east-1 may process these with compact public summaries. A retry, repair or another batch can involve further calls. Answers are excluded from the database and application logs |
| Personalized ranking | A response and keyed input fingerprint can be reused for up to five minutes in memory, bounded to 128 jobs. The cache is lost on server restart |
| Job access | The database contains a token digest, public bid numbers, scores, progress and timestamps. Access expires after 24 hours. Cleanup removes the digest, candidates, push associations and retry records. A seven-day expiry marker supports a clear expired response |
| Notifications | SNS holds device endpoints. The database stores a keyed digest and endpoint reference. An association expires at the earlier of 24 hours and job expiry. A shared endpoint can serve multiple jobs |
| Documents | The Mumbai deployment stores public listing metadata, cached text, tables, facts, excerpts and file information by bid and revision. Public documents may include buyer contact details. Original PDF downloads are temporary |
| Usage and backups | Daily model counters and per-read usage contain no prompt content. Database backups follow their own storage lifecycle. Deleting local data does not rewrite backups |

Turning off notifications requests removal of current registrations and marks jobs to prevent automatic registration. Failed attempts can be retried. **Delete my data** still removes local keys if a device is offline and explains any remaining delivery window. Already dispatched notifications cannot be recalled.

## Operational checks

Application logging excludes request bodies, query strings, search words, seller answers and access tokens. Check the actual Bedrock model-invocation logging configuration in us-east-1 before enabling live profile ranking. Verify deployment-specific access logging and retention before relying on store disclosures. See the [release checklist](release-readiness.md).

The backend end-to-end tests check database and log output. Mobile tests cover local deletion, concurrent writes, session expiry, interrupted jobs, push opt-out and retries.
