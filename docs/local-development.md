# Local development

Everything below runs without AWS credentials and without reaching GeM.

## One-time setup

Requirements: Node 22 with pnpm 10, Python 3.12 with [uv](https://docs.astral.sh/uv/),
Tesseract 5 with `eng` and `hin` language data, and `sqlite3`.

```bash
make install       # pnpm install + uv sync, frozen lockfiles
make fetch-model   # pinned bge-small-en-v1.5 into .local/models, SHA-256 verified
```

## Run the whole stack

```bash
make run-local
```

`scripts/local/run_local.sh` starts three processes and stops them all on Ctrl-C:

| Port | Process | Notes |
|---|---|---|
| 8090 | Fake GeM (`scripts/local/run_fake_gem.py`) | 36 open tenders in six product families (RO plant, solar street light, CCTV, desktop, office chair, water cooler). Each has a text main PDF with labelled EMD, ePBG, Startup and MSE lines; every fourth links a BoQ spreadsheet |
| 8091 | Static JWKS | Public key for local admin tokens, because the API only fetches JWKS over HTTP(S) |
| 8000 | API, worker and admin dashboard | SQLite and objects under `.local/run/` |

Defaults: `AI_PROVIDER=disabled` (reads finish with labelled rules only and `MODEL_INCOMPLETE`
for the AI summary) and `PUSH_PROVIDER=disabled`. To exercise Bedrock locally, export AWS
credentials for the owner account and `AI_PROVIDER=bedrock` before `make run-local`; this makes
real, billed calls in us-east-1.

### Admin dashboard

Open `http://127.0.0.1:8000/admin/`. Cognito's hosted sign-in cannot run locally, so mint a
local admin token signed by the key in `.local/dev-admin/` (created on first use, mode 0600,
never committed) and call the admin API directly:

```bash
TOKEN=$(uv --directory services/backend run python ../../scripts/local/dev_admin_token.py)
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: $(uuidgen)" \
  http://127.0.0.1:8000/v1/admin/catalog/refresh
```

To use the dashboard itself with that token, put it in the page's session storage under
`onbusiness.admin.tokens` as `{"accessToken": "<token>", "refreshToken": null, "expiresAt": <ms>}`.

### Mobile app against the local API

`API_PUBLIC_URL=http://<your LAN IP>:8000 pnpm --filter @onbusiness/mobile start`, then open the
development build. The API listens on 127.0.0.1 by default; set `API_HOST=0.0.0.0` for
`make run-local` when a phone on the LAN needs it. See `docs/mobile.md`.

## Tests

| Command | What it runs |
|---|---|
| `make backend-test` | Backend unit tests, integration tests against the fake GeM, and the end-to-end tests |
| `make e2e` | Builds the TypeScript packages, then the end-to-end tests: real Uvicorn servers for the fake GeM and the API over HTTP, the seller and owner journeys, privacy checks on the database and logs, and the generated `@onbusiness/api-client` driving the same server from Node |
| `make ts-test` | Mobile, admin, API client, design tokens, shared types and CDK tests |
| `make lint`, `make backend-typecheck`, `make ts-typecheck` | Ruff, mypy (strict), ESLint, Prettier, `tsc` |
| `make openapi-check` | Fails if `openapi.json` or the generated client is out of date |
| `make cdk-synth` | Offline synth of both stacks with cdk-nag |

The Litestream backup test needs the pinned `litestream` binary on `PATH` (or `LITESTREAM=`);
it is skipped otherwise. The real-model search test needs `make fetch-model`.

## Performance checks

```bash
# Warm latency of the running local stack (search, feed, detail), client-side over loopback
uv --directory services/backend run python ../../scripts/local/measure_latency.py
# Search cost at production catalog size with the real query embedder
uv --directory services/backend run python ../../scripts/local/bench_search_scale.py --tenders 60000
```

Results are recorded in `docs/validation-report.md`.
