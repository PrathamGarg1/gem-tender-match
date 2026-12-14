# Implementation status — historical record

> This record predates the current release candidate. Use [release readiness](release-readiness.md) for the latest checks and [architecture](architecture.md) for current defaults.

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
- [x] Concurrent list walk with one shared GeM session and AIMD concurrency (starts at 4, grows by one per round of clean pages up to `GEM_LIST_CONCURRENCY`, default 20, max 50; a 429 halves it and honours `Retry-After`), drop to one request at a time on a 403, HTML or bot page, and a watermark-plus-set checkpoint so resume after a crash skips no page - `tests/integration/test_catalog_concurrency.py`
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
- [x] Jest (30 tests), `tsc --noEmit`, `expo-doctor` 20/20, Hermes export for Android and iOS, `expo prebuild` in CI; EAS profiles `development`, `development-simulator`, `preview`, `production`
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

## Gate 8: AWS CDK and operations (complete in code, nothing deployed)

- [x] Stateful stack: KMS key with rotation, versioned private S3 bucket with per-prefix lifecycle and Bucket Keys, ECR (immutable, scan on push, keep 10), Cognito admin pool (no self sign-up, TOTP MFA required in prod, `admins` group, PKCE public client), two generated HMAC secrets, 30 GiB encrypted gp3 data volume; retained with termination protection in prod
- [x] Application stack: two public subnets and no NAT; ALB with HTTPS, HTTP redirect, 120 s idle timeout, invalid-header dropping and deletion protection; DNS-validated or imported certificate; Route 53 alias; one Graviton instance (c7g.xlarge in production) on AL2023 ARM with IMDSv2 (hop limit 1), no key pair, no SSH, Elastic IP; the instance attaches the retained data volume itself so replacement works; log groups; seven alarms on an encrypted topic, plus two CPU credit alarms on burstable types; optional CloudTrail
- [x] Instance role scoped to the four S3 prefixes, the one Bedrock model ARN, the three named SNS platform applications and their endpoints, the two application secrets (never push credentials), ECR pull, its own SSM parameters and logs, and `PutMetricData` limited to its namespaces
- [x] Offline `cdk synth` for dev and prod with the cdk-nag AwsSolutions pack passing (each acknowledgement has a reason) and no context lookups - `infra/cdk/test/stacks.test.ts` (17 tests), ESLint with `eslint-plugin-awscdk`, Prettier, `tsc`
- [x] Instance bootstrap (`infra/cdk/instance`): data volume found by NVMe serial and mounted by UUID, formatted only when blank; pinned Litestream with checksum; first-boot restore only when `app.db` is absent; container with host networking, all capabilities dropped and awslogs; CloudWatch agent for memory, disk and EMF; shellcheck clean
- [x] Operational metrics over EMF (`OldestQueuedReadAgeSeconds`, `TenderReadFailures`, `ActiveAnalysisJobs`) and the backup restore test metric - `services/backend/tests/unit/test_ops_metrics.py`
- [x] Backup: Litestream with a 10 s sync, daily snapshots, restore test every 12 hours (the only timer), point-in-time restore script that verifies before swapping and keeps the old file - `tests/integration/test_backup_restore.py` runs the real pinned binary
- [x] Owner scripts in `scripts/deploy`: bootstrap, synth, diff, deploy, image build and push (linux/arm64, immutable tag in SSM), instance update over SSM, SQLite restore, backup check, HMAC rotation, admin user creation, GeM probe, post-deploy smoke test; every mutating script needs the right account and a typed confirmation - `services/backend/tests/unit/test_deploy_scripts.py`
- [x] HMAC rotation in place: the previous job-token key is read from the secret's `AWSPREVIOUS` version - `services/backend/tests/unit/test_secrets.py`
- [x] Read-only GeM contract probe built into the image (`python -m app.gem.probe --pdf`) - `tests/integration/test_gem_probe.py`
- [x] Runtime image (`services/backend/Dockerfile`): digest-pinned bases, admin built in, Tesseract eng+hin, pinned embedding model, non-root user, one Uvicorn worker; CI builds it and checks `/v1/health/live` (Docker is not available on this build machine)
- [x] Docs: `docs/aws-deployment.md`, `docs/operations.md`, `docs/cost.md` (Price List API rates, about $60 a month fixed plus Bedrock usage)
- [blocked] `cdk bootstrap`, deploy, image push and every live check: need the owner's domain, hosted zone and AWS credentials

## Gate 9: end-to-end validation (local part complete; live gates need the deployed stack)

- [x] Local fake-GeM end-to-end over real HTTP servers: owner refresh, seller search, analysis, push, ranking, detail with evidence and BoQ, one-active-analysis limit, notification removal, privacy checks on the database and logs, and the generated TypeScript client from Node - `tests/e2e/test_local_stack.py` (also run in CI after the TypeScript build)
- [x] `make run-local`: fake GeM with 36 demo tenders, local JWKS and the API with the real embedding model; local admin tokens from `scripts/local/dev_admin_token.py`; smoke test `--local` passes; recorded admin dashboard walkthrough
- [x] Gate A/B tooling: `python -m app.ops.validation` (read-only figures per tender and overall) and `scripts/deploy/validation_report.sh` (through SSM in chunks); templates in `docs/validation-templates.md`; unsupported model claims dropped per read are now stored for it
- [x] Admin dashboard shows the last finished run (state and error code) when nothing is running
- [x] Performance measured locally (warm search p95 20.8 ms; 60,000-tender search p95 37.7 ms on the build VM); `scripts/local/measure_latency.py`, `scripts/local/bench_search_scale.py`
- [x] Docs: `docs/validation-report.md` (all results, live checks in order), `docs/local-development.md`, `docs/environment.md`, `docs/privacy.md`, catalog refresh, rebuild and incident playbook in `docs/operations.md`
- [blocked] Five-tender live gate (needs the deployed stack and GeM reachable from the instance)
- [blocked] Fifty-tender live gate; production readiness cannot be declared before it passes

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
| CDK validation | cdk-nag 3.x reports through CDK policy validation (`Validations.of(...)`), so any unacknowledged AwsSolutions finding fails `cdk synth`. |
| Availability Zones | Instance and data volume in `ap-south-1b`; the ALB's second zone is `ap-south-1c`. Zones are configuration, never looked up, so synth needs no credentials. `ap-south-1a` had no t4g.medium capacity on 13 Dec 2026. |
| Instance size | Production c7g.xlarge (4 vCPU, 8 GiB, not burstable) so catalog rebuilds and OCR run at full speed; t4g.xlarge is the fallback if capacity is short (`INSTANCE_TYPE=t4g.xlarge` for diff and deploy). Development t4g.medium in unlimited credit mode. The CPU credit alarms exist only for burstable types. |
| Root and data volumes | 20 GiB root, 30 GiB data, both gp3 at baseline performance and encrypted with the stack key. |
| Image tag | `YYYYMMDDHHMMSS-<12-char commit>` in an immutable ECR repository; the tag lives in SSM `/onbusiness/gem-tender-match/{env}/image-tag`, created as `none`. |
| Deploy order | Stateful stack, then application stack, then image push, then `update_instance.sh`. The service retries every 15 s until an image exists. |
| Litestream | v0.5.20, 10 s sync interval (about 10 s RPO), daily snapshot kept 7 days, noncurrent S3 versions kept 30 days. |
| Backup alarm | CloudWatch caps an alarm window at one day, so the restore test runs every 12 hours and the alarm needs 24 hourly periods with no success. |
| ALB access logs | Off: they would record client IPs and paths for no operational need at this scale. |
| CloudTrail | Not created by default (most accounts already have a trail); `CREATE_CLOUD_TRAIL=true` adds a multi-region trail with file validation into its own bucket. |
| Cognito plan | Essentials feature plan; the Plus plan (cdk-nag COG8) is acknowledged as unnecessary for one owner account with required TOTP. |
| Alarm e-mail | Optional `ALARM_EMAIL`; without it alarms go only to the SNS topic. |
| Domain | Approved by the owner on 13 Dec 2026. `onbusiness.in` stays at GoDaddy; the subdomain `mobile.onbusiness.in` is delegated to Route 53 zone `Z10186111GMKA8FBDSBOM`. Production API and admin dashboard at `https://api.mobile.onbusiness.in` (admin under `/admin/`: one certificate, one ALB rule and one Cognito callback host); development at `api-dev.mobile.onbusiness.in`. The ACM certificate is DNS-validated in that zone. Mobile preview and production builds point at `https://api.mobile.onbusiness.in`. `deploy.sh` and `diff.sh` check read-only that the zone ID is the public zone `mobile.onbusiness.in`. |
| E2E second device | The Node client journey sends its own `X-Forwarded-For`, as a second phone behind the ALB would, because one device may have only one active analysis. |
| Gate metrics source | Gate A/B figures come from what the backend stores per read (`tender_reads`, `tender_files`, `work_leases`); rule accuracy and missed attachments are checked by hand against the PDFs. |
| Search latency target | Measured client-side on loopback locally and by `took_ms` on the instance; the 50 ms target applies to warm searches. |
| Local admin sign-in | Cognito hosted UI cannot run locally; local admin tokens are signed by a throwaway key under `.local/dev-admin/` and served through a localhost JWKS. Production refuses non-HTTPS JWKS URLs. |
| Request HMAC rotation | Rotating the request secret invalidates idempotency de-duplication across the restart and stored device-token digests; devices re-register on their next analysis. Rotate it only on suspected exposure. |

## Environment notes

- 13 Dec 2026: the local Android development build (`scripts/local/android_dev_build.sh`, debug APK with expo-dev-client) succeeded in 15 min 45 s and produced `app-debug.apk` (278 MB, all ABIs, debug). It was not installed on a device.
- 13 Dec 2026: the AWS Pricing tool was unavailable, so `docs/cost.md` uses the public AWS Price List API files for ap-south-1 and us-east-1 (offers effective 1 Dec 2026).
- 13 Dec 2026: `test_adaptive_batches_10_20_then_stop_and_privacy` had a timing race (the first batch could finish before the "rank too early" check). The scripted model is now gated, so the test is deterministic.

- 12 Dec 2026: live Bedrock access confirmed by the manager and the coordinator (model ACTIVE and ON_DEMAND, Converse smoke, full extraction smoke). Details in `docs/validation-report.md`.
- Owner-run AWS scripts need `botocore[crt]` when credentials come from `aws login`; it is a backend dev dependency.

- 12 Dec 2026, 20:37 IST: a TLS connection from this build machine to `bidplus.gem.gov.in:443` was reset (`SSL_ERROR_SYSCALL`). The owner sees the same reset from his machine, so GeM likely blocks these egress ranges. The live GeM contract probe is deferred: it will run from the ap-south-1 EC2 instance (or another Indian egress) after deployment. All GeM behaviour is tested against the local fake GeM server.
