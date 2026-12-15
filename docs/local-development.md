# Local development

Everything below runs without AWS credentials and without reaching GeM.

## One-time setup

Use Node 22.24.0 with pnpm 10.33.4, Python 3.12 with [uv](https://docs.astral.sh/uv/),
Tesseract 5 with `eng` and `hin` language data, and `sqlite3`.

```bash
make install       # pnpm install + uv sync, frozen lockfiles
make fetch-model   # pinned bge-small-en-v1.5 into .local/models, SHA-256 verified
```

## Run the whole stack

```bash
make preview
```

1. Open [the dashboard](http://127.0.0.1:8000/admin/) and select **Refresh GeM and update index**. The first run publishes 54 sample tenders in six product families. The local dashboard uses an owner identity. Keep it on loopback.
2. Open [the seller preview](http://127.0.0.1:8000/) and search for **RO plant**. Opening a bid before analysis shows listing details. Tap **Find my best matches**, add optional answers, confirm and inspect the original sources. The default preview uses eligibility rules with no paid inference.
3. Try **Settings and privacy** to delete local data. The preview keeps seller state in tab memory. Reloading the page clears it. The native app uses Expo SecureStore.
4. Stop the stack with Ctrl-C. Reruns reuse the SQLite database and extracted documents under `.local/run/`. Set `LOCAL_RUN_DIR` to another absolute directory to start with a fresh catalog.

`make run-local` runs just the API, worker, admin and fake GeM. The fake portal uses loopback port 8090. The API defaults to port 8000. Set `GEM_PORT` and `API_PORT` to change these.

### Browser verification

```bash
pnpm exec playwright install chromium firefox webkit
pnpm test:browser --browser chromium
USE_BUILT_ASSETS=1 pnpm test:browser --browser firefox
USE_BUILT_ASSETS=1 pnpm test:browser --browser webkit
```

Run each engine separately so the publication test starts with an empty database. `pnpm test:browser` defaults to Chromium. Leave `PLAYWRIGHT_CHROMIUM_EXECUTABLE` unset for Firefox and WebKit. Only set `USE_BUILT_ASSETS=1` when the web apps and shared packages have already been built from the current code.

The suite uses the real local query embedder, scripted model responses and a local sign-in fixture. It checks publishing, browse-only search, form validation, ranking, evidence, resume, deletion, an HTTP download, offline handling, small screens and both colour schemes. It requires no live credentials. The most recent run writes captures under `.local/browser-results/`. On WebKit the dashboard uses accessibility snapshots and computed styles because the screenshot helper injects an inline style that the dashboard blocks.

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
| `make lint`, `make backend-typecheck`, `make ts-typecheck` | Ruff, mypy (strict), Prettier, `tsc` |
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
