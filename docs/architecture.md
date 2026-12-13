# Architecture

OnBusiness GeM Tender Match helps Indian GeM sellers find suitable open tenders. A seller types what they supply; the backend returns the best 50 title/category matches immediately, deep-reads the first ten on demand, and ranks them against preferences that never leave the phone except for one transient ranking request.

## Components

```mermaid
flowchart LR
  subgraph Phone
    M[Expo mobile app<br/>SecureStore: prefs, job tokens, recent searches]
  end
  subgraph ap-south-1
    R53[Route 53 A alias] --> ALB[Public ALB<br/>HTTPS ACM cert]
    ALB -->|app port, ALB SG only| EC2
    subgraph EC2[EC2 t4g.medium, AL2023 ARM64, Elastic IP]
      API[FastAPI, 1 Uvicorn worker]
      W[Durable worker loop<br/>leases, retries, batches]
      P[Process pool max 2<br/>OCR + embeddings]
      DB[(SQLite WAL + FTS5<br/>/var/lib/onbusiness-gem)]
      ADM[Admin SPA static files]
      LS[Litestream]
    end
    S3[(S3, KMS<br/>extracted text, index snapshots, backups)]
    SNS[SNS platform apps<br/>FCM v1, APNs, APNs sandbox]
    COG[Cognito user pool<br/>admins only]
  end
  BR[Bedrock Converse<br/>us-east-1 gpt-oss-120b]
  GEM[GeM bidplus / fulfilment / mkp]

  M -->|HTTPS| R53
  API --- DB
  W --- DB
  W --> P
  W -->|per-host limiter + circuit| GEM
  W --> BR
  API -->|rank, transient prefs| BR
  W --> S3
  LS --> S3
  W --> SNS
  ADM -->|PKCE| COG
```

Only Bedrock runtime calls leave ap-south-1 (to us-east-1, the proven region for this account). Everything persistent lives in ap-south-1.

## Request and data flow

```mermaid
sequenceDiagram
  participant App as Mobile app
  participant API as FastAPI
  participant DB as SQLite
  participant W as Worker
  participant GeM
  participant BR as Bedrock us-east-1
  participant SNS

  App->>API: POST /v1/search {query, start_analysis}
  API->>DB: FTS5 top 200 (no PDF, no LLM)
  API->>API: vector top 200 + weighted RRF
  API->>DB: persist job (bid numbers + order only, token digest)
  API-->>App: top 50 + job_id + one-time job_token
  W->>DB: lease tender reads for candidates 1-10
  W->>GeM: showbidDocument/{b_id} (RA parent fallback)
  W->>W: PyMuPDF links -> SSRF filter -> attachments
  W->>W: native text, Tesseract eng+hin on textless pages
  W->>W: labelled rules (EMD, ePBG, MSE, Startup...)
  W->>BR: one extraction call per uncached tender revision
  W->>DB: cache structured read + evidence
  W->>SNS: "Tender analysis ready" (job_id deep link only)
  App->>API: POST /rank with SecureStore prefs (not logged, not stored)
  API->>API: deterministic eligibility filter
  API->>BR: one compact ranking call over structured summaries
  API-->>App: best three, or "expanding" and queue next 10 (max 30)
```

## Key decisions

- **One process, one Uvicorn worker.** The API and the durable worker loop share one process so SQLite has one owner and the in-process scheduler is never duplicated. CPU-heavy OCR and embedding work runs in a process pool of at most two workers.
- **SQLite WAL is the system of record.** Leases, retries, idempotency and catalog checkpoints are all rows, so work survives restarts. Litestream replicates continuously to S3.
- **Catalog builds are staged.** A refresh walks GeM into `catalog_run_rows`, embeds only new or changed rows into `catalog_run_embeddings`, verifies a new vector matrix, then commits tenders, FTS rows, embeddings and `catalog_version` in one transaction before swapping the in-memory matrix. A failed run leaves the served index untouched.
- **Search never calls a model.** FTS5 (whole-token matching for terms of three characters or fewer) plus local bge-small-en-v1.5 vectors fused with weighted reciprocal-rank fusion.
- **Rules own labelled fields; AI owns summaries.** EMD, ePBG, Startup/MSE relaxation, turnover and experience come from label-aware parsers and are never overwritten by the model. The model returns items, places and special requirements, each citing numbered source lines that are validated before storage.
- **Preferences stay on the phone.** Ranking is client-assisted: the phone resends preferences for each ranking step; the server uses them in memory only.
- **No scheduler.** Catalog refresh and rebuild are started manually from the admin dashboard. Only safety work (lease recovery, expiry, backups) runs automatically.

See `docs/adr/` for the individual decision records, `docs/data-model.md` for tables and `docs/gem-endpoints.md` for the external contract.
