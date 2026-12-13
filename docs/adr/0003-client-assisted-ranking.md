# ADR 0003: Client-assisted ranking with transient preferences

Status: accepted

## Context

Seller preferences (states, capabilities, EMD tolerance, Startup/MSE status, turnover, experience) must never be stored on the server, yet adaptive expansion from 10 to 20 to 30 candidates depends on them.

## Decision

- The phone stores preferences in Expo SecureStore and sends them only in `POST /v1/analysis-jobs/{id}/rank`.
- The server applies deterministic eligibility rules in memory and makes one compact Bedrock call over structured summaries (never raw PDF text).
- When fewer than three strong matches exist and fewer than 30 candidates were processed, the server atomically queues the next 10 and returns `expanding`. The phone waits for the batch, then resends its preferences.
- Remote push fires only when an extraction batch is ready. Personalized results are never pushed.
- Request bodies on rank, search and notification endpoints are never logged; Bedrock invocation logging stays disabled.

## Consequences

If the app is closed, expansion pauses after the current batch until the phone reopens and resends preferences. This is the intended privacy trade-off.
