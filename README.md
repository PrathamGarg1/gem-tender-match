# OnBusiness Tenders

[Open the seller app](https://api.mobile.onbusiness.in/) · [Download the Android APK](https://api.mobile.onbusiness.in/downloads/onbusiness-tenders.apk) · [Check the live catalog](https://api.mobile.onbusiness.in/admin/)

Search the open GeM catalog by keyword and meaning. Browsing returns up to 50 open tenders and does not trigger document analysis. Choose **Find my best matches** to check bid documents while you fill in an optional business profile. Production checks ten bids at a time, up to thirty, and returns up to five matches with supporting evidence. The local demo checks all fifty together.

The seller app and dashboard share the same catalog and API. Everyone can view catalog status and preview a search. Run history and publishing controls require administrator sign-in.

See [release readiness](docs/release-readiness.md) for tested versions, live checks and release blockers. The [architecture guide](docs/architecture.md) explains what is sent to AI and where the data lives.

Not affiliated with GeM or the Government of India.

## Repository layout

| Path | Contents |
|---|---|
| `apps/mobile` | Expo React Native seller app for Android, iOS and web |
| `apps/admin` | React dashboard with public search and protected operations |
| `services/backend` | FastAPI API plus durable worker (Python 3.12) |
| `packages/api-client` | TypeScript client generated from the backend OpenAPI document |
| `packages/shared-types` | Mobile/admin-safe types and helpers |
| `packages/design-tokens` | Semantic colours, spacing, motion and typography |
| `infra/cdk` | AWS CDK v2 (TypeScript) for ap-south-1 |
| `scripts/` | Local, deployment and smoke-test scripts |
| `tests/` | Integration and end-to-end tests with a local fake GeM server |
| `docs/` | Architecture, API, operations, privacy and deployment guides |

## Local quick start

Use Node 22.24.0 with pnpm 10.33.4, Python 3.12 with [uv](https://docs.astral.sh/uv/), Tesseract with `eng` and `hin` language data.

```bash
make install           # pnpm install + uv sync (frozen lockfiles)
make fetch-model       # pinned bge-small-en-v1.5 artifact, checksum verified
make test              # backend + TypeScript tests
make openapi           # regenerate openapi.json and the TypeScript client

make preview           # seller web preview at / and catalog admin at /admin/
make run-local         # fake GeM + API + admin dashboard on http://127.0.0.1:8000
make e2e               # end-to-end tests over real HTTP, including the TypeScript client
pnpm exec playwright install chromium
pnpm test:browser      # isolated admin and seller browser tests
```

## Documentation

| Document | Contents |
|---|---|
| `docs/local-development.md` | Local stack, fake GeM, local preview, tests, benchmarks |
| `docs/architecture.md`, `docs/adr/` | Architecture, data flow and decisions |
| `docs/gem-endpoints.md` | GeM endpoints and request shapes |
| `docs/environment.md` | Every backend environment variable |
| `docs/aws-deployment.md` | Bootstrap, synth, diff, manual deploy, Cognito owner and MFA |
| `docs/operations.md` | Daily catalog refresh, rebuild and recovery, alarms, incident playbook, backups, secret rotation |
| `docs/push-setup.md` | FCM HTTP v1 and APNs token setup in SNS |
| `docs/mobile.md`, `docs/store-submission.md` | Development and store builds, store privacy answers |
| `docs/privacy.md` | What is kept, where, for how long, and how deletion works |
| `docs/cost.md` | Monthly cost by category |
| `docs/validation-report.md`, `docs/validation-templates.md` | Test results, measurements, live checks still to run, Gate A and B templates |
| `docs/implementation-status.md` | Historical build notes |
