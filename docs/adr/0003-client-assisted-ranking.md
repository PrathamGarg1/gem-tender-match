# ADR 0003. Client-assisted ranking with transient preferences

Accepted and updated on 14 December 2026.

## Decision

The phone stores preferences in Expo SecureStore. Each job owns its own answer snapshot. Only the rank request submits the answers to the backend. It includes search words for jobs confirmed on the new form when the server supports them. The server evaluates known eligibility requirements first and passes compact bid summaries, short cited excerpts and seller answers to the model.

Production checks groups of 10, up to 30 candidates. Fewer than five strong matches can trigger the next group. The local demo checks all 50 candidates in one batch. The phone waits until that batch is ready before requesting another comparison. A notification says the document batch is ready without including individual matches or profile data.

A bounded, five-minute response cache in the server process reduces repeat model calls after a lost response. Its key covers the validated inputs and current document revisions. It stores no raw seller form. Job-specific results do not go into the shared document cache.

## Consequences

Reading continues in the background. The owner of the job token must return with the preferences to request a ranking. The API supports older clients through the first three entries in `best_three`. New clients use `recommendations` and `ranking_method`.
