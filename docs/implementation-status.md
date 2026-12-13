# Implementation status

Checklist of build gates from the master specification. A gate is complete only when its tests and acceptance checks pass. Live AWS work is never claimed until it has actually run.

Legend: `[x]` done and verified locally, `[ ]` not done, `[~]` in progress, `[blocked]` needs owner input or credentials.

## Gate 0: repository and contracts (complete)

- [x] pnpm monorepo (`apps/*`, `packages/*`, `infra/cdk`) with committed `pnpm-lock.yaml`
- [x] Python 3.12 backend with `pyproject.toml` and committed `uv.lock`
- [x] Typed configuration (`app/config/settings.py`) and secret resolution (Secrets Manager ARNs, local-only direct values)
- [x] SQLite WAL connection pool, migration runner, initial schema (`migrations/0001_initial.sql`)
- [x] Pydantic v2 OpenAPI contracts for every core type; exported `openapi.json`
- [x] Generated TypeScript client (`packages/api-client`), shared types, design tokens (contrast-tested)
- [x] Fake/local interfaces: local object store, injectable embedder, fake model/SNS seams in the container
- [x] ADRs 0001-0004, `docs/architecture.md`
- [x] Health and empty search contract tests pass

## Gate 1: GeM catalog and search (complete)

- [x] Exact list client (payload, headers, form fields, parsing, normalization, schema drift) - `tests/unit/test_gem_listing.py`
- [x] Per-host token bucket limiter, in-flight caps, interactive priority, circuit breaker - `tests/unit/test_limiter.py`
- [x] SSRF-safe HTTP layer (redirect revalidation, byte limits, bot/login/HTML detection) - `app/gem/http.py`
- [x] Manual refresh and full rebuild: durable lock (409), page checkpoints, run-level retries, cancel, resume, restart recovery, idempotency - `tests/integration/test_catalog_refresh.py`
- [x] Staged build: only new/changed rows embedded, closures, single-transaction commit, old index kept on failure
- [x] FTS5 whole-token acronyms + bge-small-en-v1.5 + weighted RRF top-50 hybrid search
- [x] Atomic index swap, concurrent reads during swaps - `tests/integration/test_search_quality.py`
- [x] Real-model test: "RO plant" ranks RO and reverse-osmosis tenders above acids and pipettes; warm search under 50 ms

## Gate 2: document reader (complete)

- [x] Main PDF fetch with `%PDF` magic validation and reverse-auction fallback (stored `b_id_parent`, then exact bid lookup) - `tests/integration/test_document_reader.py`
- [x] URI annotation discovery on every page, exact dedupe, standard-document skip rules, SSRF validation (scheme, userinfo, IP literal, port, host allowlist, private DNS) - `tests/unit/test_documents_safety.py`
- [x] Attachment downloads in document order with main-PDF Referer, redirect revalidation on every hop, per-file and per-tender byte budgets, bot/login/HTML detection, per-host circuit breaker
- [x] Magic-byte type detection (names and Content-Type ignored), PDF/DOCX/XLSX/CSV/TSV/text extraction with page, sheet, row and cell coordinates, ZIP bomb and traversal limits - `tests/unit/test_extraction.py`
- [x] Tesseract eng+hin OCR of textless pages at 300 DPI in a spawn process pool (rotation via OSD, deskew, preprocessing), per-line confidence, unreadable pages give `ocr_incomplete`; temp files 0600 and deleted
- [x] Extracted text as JSONL.gz (plus table rows for BoQ) under `extracted-text/{bid}/{revision}/{file_id}`; raw bytes never stored
- [x] Cache by listing revision and exact URL; reuse within 24 hours, conditional `If-None-Match`/`If-Modified-Since` revalidation after that (304 reuse)
- [x] Failed or unsupported attachments are explicit per file (`error_code`) and mark the read `source_incomplete` with a warning

## Gate 3: rules and Bedrock (complete)

- [x] Label-aware rules over the main PDF: EMD and ePBG (section-scoped Required), ePBG percentage and duration, Startup/MSE relaxation and separate variants (partial stays partial), turnover (lakh), OEM turnover, experience, past performance, quantity, category, ministry, department, organisation, documents required, bid end/opening, validity, delivery days, evaluation method. Footer tokens removed, flattened and wrapped labels, absent and conflicting values - `tests/unit/test_rules.py`
- [x] Numbered evidence with global line IDs, boilerplate removal, main header kept, 40,000 per source and 96,000 total, round-robin across sources, `model_input_truncated` - `tests/unit/test_model_extraction.py`
- [x] Deterministic BoQ rows from XLSX/CSV/TSV/DOCX tables, stored complete and linked to evidence lines
- [x] Bedrock Converse client (us-east-1, temperature 0, reasoning_effort low, adaptive retries 5 attempts total, timeouts, retryable vs non-retryable errors); text blocks only, reasoningContent skipped, `max_tokens` stop treated as malformed
- [x] Extraction prompt that treats document lines as inert; JSON parse with one repair retry, else `MODEL_INCOMPLETE`
- [x] Evidence validator: cited lines must exist and be supplied, numbers must appear in the evidence, conditional evidence needs conditional wording, cities and pincodes must appear, no prices, no rule-field repeats, limits 8/5/10 with truncation flags. Prompt-injection test confirms extra keys and invented claims are discarded
- [x] Tender read service: cache by listing revision with 24-hour freshness, previous result kept visible as stale until a replacement succeeds, model output persisted before validation so a crash does not pay twice, daily token budget, AI disabled path - `tests/integration/test_tender_read.py`
- [x] Bedrock smoke script `scripts/deploy/bedrock_smoke.py` (live access and extraction results recorded in `docs/validation-report.md`)

## Gate 4: durable jobs and ranking (complete)

- [x] `POST /v1/search` with `start_analysis`: transient search, top 50 bid numbers and scores stored, first 10 queued, fresh cached reads reused; 256-bit job token returned once and stored as a keyed digest - `tests/integration/test_analysis_jobs.py`
- [x] Idempotency (HMAC of key and canonical request; replay returns the same job, conflict is 409) and abuse controls checked before anything is stored or queued: 1 active job per IP, 3 jobs per hour per IP, global queue ceiling, daily AI token budget (429 with Retry-After and stable codes)
- [x] Durable work leases with owner, lease deadline, heartbeat, attempt count and next_attempt_at; startup reclaims a dead worker's leases; retries 1 min / 10 min / 1 h then FAILED; worker killed at every stage resumes with no duplicate files or model calls - `tests/integration/test_worker_recovery.py`
- [x] Batch readiness tracking, adaptive 10/20/30 expansion through the rank endpoint (atomic, single winner), stop at 30
- [x] `POST /v1/analysis-jobs/{id}/rank`: preferences used in memory only, deterministic eligibility (EMD limit, turnover and experience with full or partial Startup/MSE relaxation, service states, incomplete-read cautions), one compact Bedrock call (maxTokens 1536), validation against invented bids, evidence IDs, prices and unsupported numbers - `tests/unit/test_ranking.py`
- [x] `GET /v1/analysis-jobs/{id}` polling and `GET .../events` SSE with heartbeat and Last-Event-ID resume
- [x] 24-hour expiry: candidates, token digest, push links and idempotency rows deleted, tender reads kept, HTTP 410 `job_expired` from a tombstone
- [x] Privacy test: query text, preferences and job token absent from every database table and every log record after a full run

## Gate 5: mobile (complete)

- [x] Expo SDK 58 app (`apps/mobile`, expo-router): Home search with recent searches, Results with catalog freshness, Preferences sheet, Analysis progress and best three, Tender detail with file read status, Settings with delete-my-data, not-found screen
- [x] Preferences, recent searches and job tokens only in SecureStore; preferences sent only to the rank endpoint; best-three results cached in memory only
- [x] Polling every 2 s with app-state pause/resume and offline backoff up to 30 s; one rank call per ready batch; expansion to 20 and 30 handled
- [x] Offline banner, error, empty, expired-job and catalog-unavailable states; `onbusinessgem://analysis/{id}` and `https://{domain}/analysis/{id}` deep links
- [x] Accessibility: labelled controls, 48 dp minimum targets, dynamic type, reduced motion, light and dark themes - `apps/mobile/__tests__/accessibility.test.tsx`
- [x] Jest (28 tests), `tsc --noEmit`, `expo-doctor` 20/20, Hermes export for Android and iOS, `expo prebuild` in CI; EAS profiles `development`, `development-simulator`, `preview`, `production`
- [x] Store submission notes and app privacy answers in `docs/store-submission.md`; run instructions in `docs/mobile.md`

## Gate 6: notifications (complete, live delivery pending credentials)

- [x] `PUT` and `DELETE /v1/analysis-jobs/{id}/notification` with the job token; device token stored only as a keyed digest plus the SNS endpoint ARN; target expiry at most 24 hours - `tests/integration/test_notifications.py`
- [x] AWS endpoint reconciliation (create, get attributes, recreate when deleted, set token and `Enabled=true`), minimal payload (job ID and deep link only) with GCM, APNS and APNS_SANDBOX keys, transient retry up to 3 times, invalid or disabled endpoints deleted
- [x] Worker delivers when a batch becomes ready and removes the link; expired, disabled and unreferenced targets are purged with their SNS endpoints
- [x] Mobile: permission prompt when analysis starts, native token via `getDevicePushTokenAsync`, re-registration for each expansion batch, notification tap routing by job ID only, "Stop notifications" and delete-my-data revoke the server registration
- [x] Owner script `scripts/deploy/configure_sns_platform_apps.py` (dry run by default): reads FCM and APNs credentials from Secrets Manager, creates or updates GCM, APNS_SANDBOX and APNS platform applications, writes only their ARNs to SSM - `tests/unit/test_configure_sns_script.py`; guide in `docs/push-setup.md`
- [x] Public pages on the API domain: `/privacy`, `/.well-known/apple-app-site-association`, `/.well-known/assetlinks.json`, and an `/analysis/{id}` fallback page - `tests/contract/test_public_pages.py`
- [blocked] Live device delivery: needs the owner's Firebase project, APNs key, and a deployed stack

## Gate 7: admin (complete, live Cognito login pending deployment)

- [x] React and Vite dashboard (`apps/admin`) served by the API under `/admin/`: Cognito hosted-UI sign-in with authorization code and PKCE (S256, state check, public client, no secret), token refresh, sign-out with refresh-token revocation - `apps/admin/src/admin.test.tsx`
- [x] Catalog screen: last successful refresh (IST), open tenders, index version, stale warning after 24 hours, Refresh GeM and update index, Full index rebuild (type REBUILD, then a second confirmation)
- [x] Current run: mode, start, state and phase, GeM page of total, rows seen, new, changed, closed, embedded, errors; safe cancel with confirmation; resume of interrupted, cancelled or failed runs
- [x] Idempotency-Key reused when a start's outcome is unknown; conflict (`catalog_run_active`) shown plainly
- [x] Backend access-token validation (token_use, client_id, issuer, signature, expiry, admins group) and non-admin rejection - `services/backend/tests/unit/test_admin_auth.py`; refresh idempotency, mutual exclusion, rebuild confirmation, cancel and resume - `tests/integration/test_catalog_refresh.py`
- [x] Admin pages served with strict CSP (no inline script), frame-ancestors none, COOP, HSTS outside local, assets confined to the build directory - `services/backend/tests/contract/test_admin_ui.py`
- [x] Guard test: no scheduler, timer, EventBridge rule or code path other than the admin API starts or resumes a catalog run

## Gate 8: AWS CDK and operations

- [ ] Stateful and application stacks, cdk-nag, assertions, deployment scripts, alarms

## Gate 9: end-to-end validation

- [ ] Local fake-GeM end-to-end
- [blocked] Five-tender live gate (needs deployed stack, Bedrock access, GeM reachability)
- [blocked] Fifty-tender live gate

## Assumptions

Decisions made without asking, per the owner's instruction to proceed with sensible defaults:

| Topic | Assumption |
|---|---|
| Branching | One feature branch `cursor/gem-tender-match-build-d668` and one pull request updated gate by gate. |
| TypeScript | TypeScript 5.9.3 for packages, admin and CDK (TypeScript 7 is current on npm but tooling such as typescript-eslint and Expo still target 5.x). |
| Mobile SDK | Expo SDK 58 (current stable `latest` tag), versions resolved through `expo install`. |
| Python tooling | uv with committed `uv.lock`; ruff for format and lint, mypy strict for types. |
| Embedding artifact | `Qdrant/bge-small-en-v1.5-onnx-Q` at revision `aa8f8b060edb00e03bfdd08813a2949946c8ba55` (fastembed's source for `BAAI/bge-small-en-v1.5`), SHA-256 pinned per file in `scripts/local/fetch_embedding_model.py`, baked into the image. |
| Money | Whole rupees as integers (`max_emd_inr`, EMD amounts). Turnover in whole lakh. |
| Analysis job status | `processing` (batch running), `batch_ready` (waiting for the phone to rank), `complete`. |
| Rank before batch ready | Returns HTTP 409 `batch_not_ready` with `Retry-After`. |
| Idempotency-Key | Optional for plain search; required when `start_analysis=true` and for admin refresh/rebuild. |
| Strong match | `strong_match=true` from the model and `fit_score >= 70` (configurable `STRONG_MATCH_MIN_SCORE`). |
| Catalog resume | Interrupted, cancelled or failed runs can be resumed within 24 hours of start; older runs must start fresh. |
| GeM `end_at` | `final_end_date_sort` values with `Z` are treated as UTC; `GEM_END_DATE_Z_IS_IST=true` switches to IST wall-clock if live Gate A shows otherwise. |
| Admin resume endpoint | Added `POST /v1/admin/catalog-runs/{run_id}/resume` (the spec requires resuming interrupted runs; no endpoint was listed). |
| Attachment file ids | `sha256(bid|revision|exact_url)[:20]`; the file name comes from `Content-Disposition`, else the URL path. |
| Main PDF not yet generated | `main_pdf_unavailable` is retryable (GeM sometimes generates the PDF late); job-level retry limits decide when it fails. |
| Unsupported attachments | Images, plain ZIPs and other non-document formats are recorded as `unsupported` and counted toward `source_incomplete`; they are never OCRed. |
| Evidence IDs | `E{n}` where `n` is the global line number shown to the model as `[n]`. |
| Bedrock retries | botocore adaptive mode with `total_max_attempts=5` (botocore's `max_attempts` counts retries only, so 5 there would mean 6 calls). |
| Reasoning tokens | gpt-oss reasoning counts against `maxTokens`; `maxTokens` stays 2048 as specified, and a `max_tokens` stop uses the one repair retry. Raise it only if the live `--extract-sample` run shows truncation. |
| AI budget day | `ai_usage_daily` days are IST calendar days. When the daily token budget is exhausted the read completes as `MODEL_INCOMPLETE` with labelled rules and BoQ. |
| Rule-field overlap | Model special points mentioning EMD, ePBG, PBG, MSE/MSME, Startup, turnover, past experience or ministry are dropped, because the labelled rules own those fields. |
| Extraction prompt version | `extract-v1`, stored as `model_version`; a prompt change makes cached reads stale. |
| Wrong or missing job token | HTTP 404 `job_not_found`, the same as an unknown job, so the API does not confirm that a job ID exists. |
| Expired jobs | A tombstone row (status `expired`, empty token digest, no candidates) answers 410 for 7 days, then is deleted. |
| Idempotent replay of a started analysis | Same key and same request returns the same job with a newly issued token; the earlier token stops working. The token is never stored, so it cannot be returned again. |
| Rank when the model is unavailable | HTTP 503 `ranking_unavailable` (retryable); the app retries. No deterministic fallback ranking is shown as if it were AI-scored. |
| Rank before batch ready | HTTP 409 `batch_not_ready` with `Retry-After: 2`; the per-job rank limit is not consumed. |
| `more_candidates_available` | True when the search returned more candidates than were analysed (for example beyond 30). |
| Mobile TypeScript | The mobile app uses TypeScript ~6.0.3 because `expo install` for SDK 58 pins it; packages, admin and CDK stay on 5.9.3. |
| Mobile progress transport | The app polls `GET /v1/analysis-jobs/{id}` every 2 seconds instead of SSE (React Native has no built-in EventSource; polling pauses in the background and backs off offline). SSE remains for other clients. |
| Recommendation cache | Best-three results are kept in memory only; reopening the app re-ranks from the stored job token if the job has not expired. |
| App icons | Placeholder wordmark icons and splash generated by `scripts/local/generate_mobile_assets.py`; replace with brand artwork before store submission. |
| App identifiers | Default bundle identifier and Android application ID `in.onbusiness.gemtendermatch`, overridable with `IOS_BUNDLE_IDENTIFIER` and `ANDROID_APPLICATION_ID`. |
| When analysis starts | Analysis starts when the seller submits the Preferences sheet from Results; the search is repeated with `start_analysis=true` and an Idempotency-Key. |
| Recent searches | The last 8 searches, on the phone only. |
| Push re-registration | The server removes a job's push link after notifying, so the app registers again after each `expanding` rank response. Registration never blocks the analysis; a denied permission or `push_unavailable` only means the app keeps polling. |
| Push credential locations | Secrets `/onbusiness/gem-tender-match/{env}/push/fcm-service-account` and `/push/apns-token-key`; ARN parameters `/onbusiness/gem-tender-match/{env}/sns/{android,ios-sandbox,ios}-platform-application-arn`; platform applications named `onbusiness-gem-{env}-{android,ios-sandbox,ios}`. |
| App-link association | `IOS_TEAM_ID` and `ANDROID_CERT_SHA256` (comma-separated fingerprints) settings fill the association files; both are empty until the owner supplies them, in which case the files list no apps and only the custom scheme works. |
| Privacy policy | Served by the API at `/privacy` from the backend source, so it changes only through review. |
| Admin auth library | No Amplify: a small PKCE implementation on Web Crypto keeps the bundle small and the CSP strict. |
| Admin session storage | Access and refresh tokens are kept in `sessionStorage` (tab-scoped, cleared on sign-out); a strict CSP with no inline script limits exposure. Tokens are never sent anywhere except Cognito and `/v1/admin/*`. |
| Admin runtime config | `/admin/config.json` returns only the Cognito domain and public SPA client ID from server settings, so one admin build works in every environment. Callback URL is `https://{api-domain}/admin/callback`; sign-out URL is `https://{api-domain}/admin/`. |
| Admin scopes | `openid email`; the access token carries `cognito:groups`. |
| iOS push environments | Platform value `ios_sandbox` for development builds and `ios` for TestFlight/App Store builds. |

## Environment notes

- 12 Dec 2026: live Bedrock access confirmed by the manager and the coordinator (model ACTIVE and ON_DEMAND, Converse smoke, full extraction smoke). Details in `docs/validation-report.md`.
- Owner-run AWS scripts need `botocore[crt]` when credentials come from `aws login`; it is a backend dev dependency.

- 12 Dec 2026, 20:37 IST: a TLS connection from this build machine to `bidplus.gem.gov.in:443` was reset (`SSL_ERROR_SYSCALL`). The owner sees the same reset from his machine, so GeM likely blocks these egress ranges. The live GeM contract probe is deferred: it will run from the ap-south-1 EC2 instance (or another Indian egress) after deployment. All GeM behaviour is tested against the local fake GeM server.
