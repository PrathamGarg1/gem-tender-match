# Release readiness

Review date 14 December 2026. **Release candidate. Production acceptance is pending.**

## Local evidence

- The complete backend suite exercises real local HTTP, a fake GeM service, model fixtures, document reads, text and OCR, search, authorization, job recovery, SQLite migrations, backups and restore. Coverage was 93% in the local full run. Use the CI run matching the branch commit for current counts.
- The TypeScript workspace checks include the shared API contract, design tokens, admin, seller app and both CDK stacks. Production and development templates synthesized offline.
- Eight Chromium journeys covered seller search, shortlist, evidence, privacy, sign-in, admin publishing, pagination, small screens and both themes. The test login and AI responses are simulated.
- The seller feed and dashboard reported 54 unique demo tenders on the same catalog version. A local synthetic 60,000-listing benchmark with 100 searches measured 29.2 ms median and 32.3 ms p95 using the pinned BGE embedder. These figures exclude mobile network time.
- Expo Doctor passed 20 checks. Android and iOS JavaScript exports and generated project settings were checked. This does not establish signed installation, device notification delivery or associated-link routing.
- Local production dependency audits reported no known findings in the checked versions.

## Public document sample

A read-only sample of 50 listings open when collected included 43 goods and seven service bids. The printed closing times extracted from the main PDFs matched a second text reader on all 50. Seventeen differed from the corresponding listing dates, including reverse auctions with earlier parent documents. Inspect current amendments before relying on the original PDF. The reader identified all 110 relevant GeM links selected by the PDF annotation cross-check. Link discovery is separate from successful download and OCR. Some attachments were unavailable or incomplete. No paid model inference ran in this sample.

A separate CSV check found 34 item rows adding to 13,889 units against a printed total of 14,139. The interface preserves both totals and excludes the bid from strong matches. The public sample is separate from the live model acceptance gates.

## Before release

1. Verify a designated Cognito administrator, MFA, callback, logout and API access enforcement in the target environment. Verify Android signing fingerprints, the Apple team identifier and SNS configuration. Check Bedrock input logging and retention.
2. Verify a fresh backup by restoring to a separate database. Rehearse migrations and rollback. Apply the named IAM and load balancer settings before rolling out the compatible backend image. Preserve the existing search index.
3. Run the deployment smoke test, verify catalog freshness, compare both clients, and check closed bids and retries. Production starts with 10 checks and can expand to 30. Browse can still return 50. Confirm the permitted budget before live model validation.
4. Complete [the live validation gates](validation-templates.md) with approved model use and manual evidence checks. Verify signed Android and iOS builds on devices, including cold-start links, notification opt-out, background delivery and resume.
5. Check alarms, restore status and rollback readiness before promotion. See [operations](operations.md) and [deployment](aws-deployment.md). A passing CI run alone does not approve a release.
