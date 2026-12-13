# Privacy and deletion behaviour

Engineering view of what the system keeps, where, and for how long. The user-facing policy is
served at `/privacy` (`app/api/routes/public.py`). Store answers are in
`docs/store-submission.md`.

There are no accounts for sellers, and no users, profiles, saved searches or search history
tables (`migrations/0001_initial.sql`).

## On the phone

| Data | Where | Removed by |
|---|---|---|
| Recent searches, seller preferences | Secure storage (Keychain / Android Keystore-backed) | Settings, "Delete my data" |
| Job IDs and job tokens for open analyses | Secure storage | "Delete my data"; a 410 from the server; expiry |
| Best-three results | Memory for the app session only | App restart; "Delete my data" |

## On the server

| Data | Stored as | Kept for |
|---|---|---|
| Search text | Not stored or logged. Used in memory to search | Request only |
| Seller preferences | Not stored or logged. Sent once per batch to Bedrock (us-east-1) for ranking; model-invocation logging is off | Request only |
| Client IP | Keyed HMAC bucket in memory for rate limits; never written to SQLite or logs | Rate-limit window |
| Analysis job | Job ID, a digest of the job token, candidate bid numbers and scores | 24 hours, then a 7-day tombstone (ID and status only) so the app can show "expired" |
| Idempotency keys | Keyed digests of the key and request | Until the job expires |
| Device push token | Keyed HMAC digest plus the SNS endpoint ARN; the raw token goes only to SNS | At most 24 hours. "Turn off notifications" removes the job's link at once, and the digest and SNS endpoint as soon as no other open analysis uses them |
| Tenders, document text, reads | Public GeM tender data, not personal | Closed tenders are marked closed by the next refresh |
| Bedrock usage | Daily token counts and per-read token counts and duration; no prompt content | Life of the database |

Push messages contain only a "your analysis is ready" text and the job ID.

## Logs

JSON logs record method, route template, status, duration and correlation ID. Search, rank and
notification request bodies, query strings, job tokens, device tokens, preferences and IP
addresses are never logged. Error logs carry error codes, not content.

## Tests that enforce this

- `tests/e2e/test_local_stack.py` runs the whole journey over HTTP, then searches the SQLite
  file and every captured log record for the search words, a capability phrase, the job token
  and the device token. None may appear.
- `tests/integration/test_analysis_jobs.py` and `test_notifications.py` cover expiry, tombstones
  and immediate notification deletion.
- `apps/mobile/__tests__/detail-settings.test.tsx` checks that "Delete my data" removes searches,
  preferences, job tokens and push records from the device.
