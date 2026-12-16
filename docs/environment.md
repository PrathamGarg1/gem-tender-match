# Environment variable reference

Backend settings are read by `services/backend/app/config/settings.py` (pydantic-settings,
upper-case names). `services/backend/.env.example` lists them with safe defaults. On the
instance, `/etc/onbusiness-gem/app.env` is rendered at boot from stack outputs and SSM; secret
values are never in it. The application reads the HMAC secrets from Secrets Manager by ARN.

With `APP_ENV=production` the settings validator refuses to start when a required value is
missing, a raw secret is set instead of an ARN, the JWKS URL is not HTTPS, the pinned
embedding model directory is missing, or the fake-GeM switch is on.

## Application

| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `local` | `local`, `test`, `development` or `production` |
| `APP_NAME` | `onbusiness-gem` | Log and metric naming |
| `LOG_LEVEL` | `INFO` | JSON logs; request bodies are never logged |
| `API_PUBLIC_URL` | `http://localhost:8000` | Base for links and the `/analysis/{job_id}` fallback page |
| `ADMIN_STATIC_DIR` | unset | Built admin dashboard served at `/admin/` (`/opt/admin` in the image) |
| `PRIVACY_POLICY_URL` | unset | Defaults to `{API_PUBLIC_URL}/privacy` |
| `MOBILE_DEEP_LINK_SCHEME` | `onbusinessgem` | |
| `IOS_TEAM_ID`, `IOS_BUNDLE_IDENTIFIER` | unset, `in.onbusiness.gemtendermatch` | Served in `apple-app-site-association` |
| `ANDROID_APPLICATION_ID`, `ANDROID_CERT_SHA256` | `in.onbusiness.gemtendermatch`, empty | Comma-separated SHA-256 certificate fingerprints for Android App Links. Each fingerprint contains 32 colon-separated hex bytes. Prefix each Direct certificate with `direct=` to associate it only with the separate `.direct` package. Malformed entries are ignored. |
| `TRUSTED_PROXY_HOPS` | `1` | Proxies in front of the app (the ALB) when reading `X-Forwarded-For` |

## Storage

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_PATH` | `/var/lib/onbusiness-gem/app.db` | SQLite on the retained data volume |
| `TEMP_DIR` | `/var/lib/onbusiness-gem/tmp` | Downloads and OCR scratch; cleaned per read |
| `DB_POOL_SIZE` | `6` | Read connections; there is one writer |
| `OBJECT_STORE` | `s3` | `s3` or `local` |
| `LOCAL_OBJECT_STORE_DIR` | `/var/lib/onbusiness-gem/objects` | For `OBJECT_STORE=local` |
| `S3_BUCKET`, `KMS_KEY_ARN` | unset | Required with `OBJECT_STORE=s3` |
| `LITESTREAM_CONFIG` | unset | Reserved; the application does not read it (Litestream runs on the host) |

## GeM access

| Variable | Default | Notes |
|---|---|---|
| `GEM_BIDPLUS_BASE_URL` | `https://bidplus.gem.gov.in` | The fake GeM URL in tests |
| `GEM_USER_AGENT` | desktop Chrome string | |
| `GEM_BIDPLUS_RPS`, `GEM_HOST_RPS` | `2.0` | Requests per second per host family |
| `GEM_BIDPLUS_MAX_IN_FLIGHT`, `GEM_FULFILMENT_MAX_IN_FLIGHT`, `GEM_MKP_MAX_IN_FLIGHT`, `GEM_OTHER_MAX_IN_FLIGHT` | `4`, `4`, `4`, `2` | Concurrent requests per host family |
| `GEM_LIST_CONCURRENCY` | `20` (1 to 50) | Most catalog list pages fetched at once, on a separate list lane that shares the bidplus circuit breaker. The walk starts at `GEM_LIST_INITIAL_CONCURRENCY` and adds one request after each round of clean pages (additive increase). A 429 or an open circuit halves it (once per burst), pauses new requests for the server's `Retry-After` and holds off growth for `GEM_LIST_BACKOFF_COOLDOWN_S`. A 403, HTML, login or bot page, or a pause over 120 s (such as the circuit opened by a bot page), drops the walk to one request at a time (at `GEM_BIDPLUS_RPS`) for the rest of the run |
| `GEM_LIST_INITIAL_CONCURRENCY` | `4` (1 to 50, capped at `GEM_LIST_CONCURRENCY`) | List requests in flight when a walk starts |
| `GEM_LIST_BACKOFF_PAUSE_S` | `5` (0 to 120) | Pause after a 429 that has no `Retry-After` header |
| `GEM_LIST_BACKOFF_COOLDOWN_S` | `30` (0 to 3600) | After a back-off pause, how long concurrency stays flat before it grows again |
| `GEM_LIST_RPS` | same as `GEM_LIST_CONCURRENCY` | Cap on list request starts per second |
| `GEM_CIRCUIT_COOLDOWN_S` | `1800` | Pause after a bot or login page |
| `GEM_CONNECT_TIMEOUT_S`, `GEM_READ_TIMEOUT_S` | `10`, `60` | |
| `GEM_DOCUMENT_TIMEOUT_S` | `180` | Maximum wall time of one GeM download including retries, in seconds. A timed out optional file does not restart every file in the bid |
| `GEM_MAX_FILE_BYTES`, `GEM_MAX_TENDER_BYTES` | 50 MB, 250 MB | Per file and per tender |
| `GEM_MAX_PDF_PAGES`, `GEM_MAX_REDIRECTS` | `1000`, `5` | |
| `GEM_MAX_UNZIPPED_BYTES`, `GEM_MAX_ZIP_RATIO` | 100 MB, `100` | ZIP bomb limits |
| `GEM_EXTRA_APPROVED_HOSTS` | empty | Extra attachment hosts beyond the built-in GeM list |
| `GEM_END_DATE_Z_IS_IST` | `true` | Treat GeM listing end dates ending in Z as IST wall-clock times. Keep explicit non-Z offsets |
| `CATALOG_DAILY_REFRESH_HOUR_IST` | `5` in production, off elsewhere | Whole hour from 0 to 23. Set -1 to disable. A late worker catches up once per IST date |
| `CATALOG_INCREMENTAL_MINUTES` | `5` in production, off elsewhere | Minimum minutes between listing checks while daily refresh is enabled. Zero disables incremental updates. Full refreshes have priority. |
| `GEM_ALLOW_INSECURE_TEST_HOSTS` | `false` | Allows `http://127.0.0.1` for the fake GeM; refused in production |

## Documents and OCR

| Variable | Default | Notes |
|---|---|---|
| `OCR_LANGUAGES` | `eng+hin` | Tesseract languages |
| `OCR_WORKERS` | `4` (1 to 16) | OCR processes |
| `OCR_MIN_TEXT_CHARS` | `40` | Pages with less native text are OCRed |
| `OCR_DPI` | `300` | |

## Search

| Variable | Default | Notes |
|---|---|---|
| `EMBEDDING_MODEL_NAME` | `BAAI/bge-small-en-v1.5` | |
| `EMBEDDING_MODEL_DIR` | unset | Pinned artifact (`/opt/models/bge-small-en-v1.5` in the image) |
| `EMBEDDING_WORKERS` | `4` (1 to 16) | Embedding processes |
| `EMBEDDING_BATCH_SIZE` | `64` | Rows per fastembed call; 64 beat 256 by about 25 percent in a benchmark |
| `FEED_RATE_PER_MINUTE`, `SEARCH_RATE_PER_MINUTE` | `120`, `60` | Per client |

## Analysis jobs

| Variable | Default | Notes |
|---|---|---|
| `ANALYSIS_JOBS_PER_HOUR` | `3` | New analyses per client per hour |
| `ANALYSIS_ACTIVE_JOBS_PER_IP` | `1` | |
| `RANK_CALLS_PER_HOUR_PER_JOB` | `10` | |
| `ANALYSIS_QUEUE_CEILING` | `100` | Processing jobs; beyond this new analyses get 429 `queue_full` |
| `ACTIVE_TENDER_READ_CEILING` | `10` | Tender reads the worker runs at once |
| `JOB_TTL_HOURS` | `24` | Jobs, push links and idempotency rows expire after this |
| `MAX_CANDIDATES_PER_JOB`, `BATCH_SIZE` | Production `30`, `10`. Other environments `50`, `50` | From 1 to 50. The first value caps document checks independently of browse results |
| `STRONG_MATCH_MIN_SCORE` | `70` | With smaller batches, expansion stops after five strong matches or at the cap |
| `RETRY_DELAYS_S` | `60,600,3600` | Read and GeM list retries |
| `LEASE_SECONDS`, `WORKER_POLL_INTERVAL_S` | `120`, `1.0` | Durable work leases |
| `DEEP_READ_MAX_AGE_HOURS` | `24` | Cached reads older than this are re-checked |
| `CATALOG_RESUME_MAX_AGE_HOURS` | `24` | Interrupted catalog runs resumable for this long |

## AI (Amazon Bedrock)

| Variable | Default | Notes |
|---|---|---|
| `AI_PROVIDER` | `bedrock` | `bedrock` or `disabled` |
| `BEDROCK_REGION` | `us-east-1` | The only resource outside ap-south-1 |
| `BEDROCK_MODEL_ID` | `openai.gpt-oss-120b-1:0` | |
| `BEDROCK_EXTRACTION_MAX_TOKENS`, `BEDROCK_RANK_MAX_TOKENS` | `2048`, `3072` | Set on every call; reasoning tokens count against them |
| `BEDROCK_CONCURRENCY` | `8` (1 to 16) | Bedrock calls at once |
| `BEDROCK_DAILY_INPUT_TOKEN_LIMIT`, `BEDROCK_DAILY_OUTPUT_TOKEN_LIMIT` | 20,000,000, 2,000,000 | Cost guard, persisted across restarts; new analyses get 429 `daily_ai_budget_reached` once reached |
| `BEDROCK_CONNECT_TIMEOUT_S`, `BEDROCK_READ_TIMEOUT_S` | `10`, `120` | |

## Push notifications

| Variable | Default | Notes |
|---|---|---|
| `PUSH_PROVIDER` | `sns` | `sns` or `disabled` |
| `SNS_ANDROID_PLATFORM_APPLICATION_ARN` | unset | FCM HTTP v1 platform application |
| `SNS_IOS_SANDBOX_PLATFORM_APPLICATION_ARN`, `SNS_IOS_PRODUCTION_PLATFORM_APPLICATION_ARN` | unset | APNs token-based platform applications; see `docs/push-setup.md` |

## Admin authentication (Cognito)

| Variable | Default | Notes |
|---|---|---|
| `ADMIN_PUBLIC_OVERVIEW` | `false` in application defaults, `true` in the EC2 renderer | Enables the read-only dashboard summary at `/admin/overview.json`. Run history and administrative commands still require Cognito. |
| `COGNITO_REGION` | `ap-south-1` | |
| `COGNITO_USER_POOL_ID`, `COGNITO_APP_CLIENT_ID` | unset | Access tokens must come from this pool and client and carry the `admins` group |
| `COGNITO_DOMAIN` | unset | Hosted sign-in domain, served to the dashboard in `/admin/config.json` |
| `COGNITO_JWKS_URL` | derived from the pool | Override for local development only; must be HTTPS in production |

## Secrets

| Variable | Notes |
|---|---|
| `JOB_TOKEN_HMAC_SECRET_ARN`, `REQUEST_HMAC_SECRET_ARN` | Secrets Manager ARNs, required in production |
| `JOB_TOKEN_PREVIOUS_HMAC_SECRET_ARN` | Optional; by default the previous job-token key is read from the `AWSPREVIOUS` stage |
| `JOB_TOKEN_HMAC_SECRET`, `JOB_TOKEN_PREVIOUS_HMAC_SECRET`, `REQUEST_HMAC_SECRET` | Raw values for local and test only; refused in production |

## Deployment and metrics

| Variable | Default | Notes |
|---|---|---|
| `AWS_PRIMARY_REGION` | `ap-south-1` | |
| `HOSTED_ZONE_ID`, `HOSTED_ZONE_NAME`, `API_DOMAIN_NAME`, `ACM_CERTIFICATE_ARN` | unset | Informational in the app; the CDK reads `DOMAIN_NAME`, `HOSTED_ZONE_ID`, `HOSTED_ZONE_NAME`, `CERTIFICATE_ARN` (see `docs/aws-deployment.md`) |
| `METRICS_NAMESPACE` | `OnBusinessGem` | |
| `METRICS_EMF_ENDPOINT` | unset | `udp://127.0.0.1:25888` on the instance (CloudWatch agent) |
| `METRICS_LOG_GROUP` | unset | |

Mobile build variables are listed in `docs/mobile.md`. Deployment script variables are in
`docs/aws-deployment.md`.

## Tuning without a code change

On AWS the application reads these optional SSM parameters once at startup, under
`/onbusiness/gem-tender-match/<env>/tuning/`: `gem-list-concurrency`, `gem-list-rps`,
`gem-list-initial-concurrency`, `gem-list-backoff-pause-s`, `gem-list-backoff-cooldown-s`,
`bedrock-concurrency`, `embedding-workers`, `embedding-batch-size`, `ocr-workers` and `max-candidates-per-job`. None
exist by default. A parameter overrides the default above; a variable set in the container
environment overrides the parameter. An invalid value is logged and ignored. Set
`TUNING_PARAMETER_PATH` to another path, or to `off` to skip SSM.

```bash
aws ssm put-parameter --region ap-south-1 --type String --overwrite \
  --name /onbusiness/gem-tender-match/prod/tuning/gem-list-concurrency --value 10
scripts/deploy/update_instance.sh   # restart; the new value applies from the next catalog run
```

Delete the parameter (`aws ssm delete-parameter --name ...`) and restart to go back to the
default.
