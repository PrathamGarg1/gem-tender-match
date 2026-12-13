# ADR 0001: Single application process on SQLite WAL

Status: accepted (fixed by the product specification)

## Context

The MVP serves anonymous mobile search and a small background workload (deep reads of at most 30 tenders per search, a manual daily catalog refresh). Cost and operational simplicity matter more than horizontal scale.

## Decision

- One EC2 instance runs one FastAPI process with exactly one Uvicorn worker.
- The durable worker loop runs inside the same process as asyncio tasks.
- SQLite in WAL mode with FTS5 is the system of record. Connections are pooled with a hard upper bound, `busy_timeout` is 5 s and writes use short `BEGIN IMMEDIATE` transactions serialized in-process.
- CPU-heavy work (Tesseract OCR, bulk embedding) runs in process pools of at most two workers.

## Consequences

- No RDS, Aurora, OpenSearch or a separate vector database.
- Throughput is bounded by one instance; the abuse controls and global ceilings (100 queued jobs, 10 active reads, 4 Bedrock calls) keep it predictable.
- Backups rely on Litestream plus an automated restore-and-integrity-check.
