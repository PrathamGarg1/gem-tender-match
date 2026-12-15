# Release readiness

## Deployment verified on 15 December 2026

The [seller web app](https://api.mobile.onbusiness.in/), [catalog dashboard](https://api.mobile.onbusiness.in/admin/) and [signed Android APK](https://api.mobile.onbusiness.in/downloads/onbusiness-tenders.apk) are live on AWS. The deployed backend is `8ea7525`. Android 1.1.0 (2026121502) was built from `5e64864`. The subsequent patch changed only backend parsing and tests. Google Play accepted the bundle for internal testing. The same version was submitted for India-only closed testing. Public Play availability, Apple distribution and phone push delivery each require separate verification.

| Area | Evidence from the release |
| --- | --- |
| Public service | HTTPS, readiness, search, public pages, signed downloads, Android app links and the hosted sign-in callback checks passed. The public dashboard opens without login. Anonymous access to the administrator identity endpoint was denied. Interactive administrator sign-in with MFA remains unverified. |
| Catalog | Version 4 included 46,369 listed bids. Each had a unique keyword entry and a corresponding embedding. Open counts exclude expired bids. The restored replica passed integrity checks with all three migrations. |
| Live sync | Seller and dashboard returned the same 50 bids in the same order for each of three queries across desktop, tablet and mobile layouts. At 13:00 IST the open count dropped by 363. Both pages replenished the list automatically, with the same first 20 bids and unchanged catalog version. The Android app also removed expired bids without manual refresh. |
| Signed Android | An in-place APK update preserved recent searches on a Pixel emulator. Cold-start profile recovery, local deletion, website verification and recovery from a link without its private job key passed. A physical phone and a Play-installed copy still need testing. |
| Live model | A separate exercise used 50 civilian bids and 65 linked attachments. Six bids had incomplete OCR and 19 inputs exceeded the text budget. A live AWS request exercised retry protection, polling, events, document reading and ranking. Check the latest GeM notice before bidding. |

Repeat the [deployment checks](#before-the-next-rollout) for future releases. The screenshots below use fixtures.

### Follow-up on six partial document reads

The initial model run recorded six incomplete OCR results. A local replay of the six affected files found five empty final sheets, including three with only pagination and thin borders. The revised reader retained all previously extracted lines in those five files. In one 17-page camera scan it recovered 64 lines from seven additional pages. Eight pages still yielded no reliable text. The reader kept that document partial. The replay used local OCR without repeating model calls. See [how partial scans are handled](architecture.md#handling-partial-scans).

## Preview on a phone

These captures come from the local browser tests. They use fictional bids, a simulated model and an isolated catalog. The scores illustrate the layout. They do not measure real model performance.

[Seller home](screens/seller-home.webp) · [Shortlist](screens/seller-matches.webp) · [Source details](screens/seller-detail.webp) · [Admin dashboard](screens/admin-dashboard.webp)

| Find tenders | Check the shortlist | Inspect a tender |
| --- | --- | --- |
| ![Open bids and search](screens/seller-home.webp) | ![Shortlisted bids with cited reasons](screens/seller-matches.webp) | ![Bid details and original PDF link](screens/seller-detail.webp) |

![Admin dashboard, catalog version and open counts](screens/admin-dashboard.webp)
![Catalog publication stages and most recent run](screens/admin-history.webp)

## Local evidence

- The backend suite exercises real local HTTP, a fake GeM service, model fixtures, document reads, text and OCR, search, authorization, job recovery, SQLite migrations, backups and restore. Coverage was 93% in the local full run. Use the CI run matching the branch commit for current counts.
- The TypeScript workspace checks include the shared API contract, design tokens, admin, seller app and both CDK stacks. Production and development templates synthesized offline.
- Eleven [browser journeys](local-development.md#browser-verification) cover seller search, shortlist, evidence, privacy, sign-in, admin publishing, pagination, APK download, small screens and both themes on Chromium, Firefox and WebKit. One publishes in a second tab while the seller keeps a search open. Another advances past a closing time offline and checks that reconnecting refills the list. Both check that automatic updates leave document analysis off. The test login and AI responses are simulated.
- The seller feed and dashboard reported 54 unique demo tenders on the same catalog version. A local synthetic 60,000-listing benchmark with 100 searches measured 29.2 ms median and 32.3 ms p95 using the pinned BGE embedder. These figures exclude mobile network time.
- Expo Doctor passed 20 checks. Android and iOS JavaScript exports and generated project settings were checked. This does not establish signed installation, device notification delivery or associated-link routing.
- Local production dependency audits reported no known findings in the checked versions.

## Public document sample

A read-only sample of 50 listings open when collected included 43 goods and seven service bids. The printed closing times extracted from the main PDFs matched a second text reader on all 50. Seventeen differed from the corresponding listing dates. Nine were reverse auctions whose PDFs described earlier parent bids. The other eight require checking the latest amendments. Two documents specified different deposits for different schedules. Schedule-specific amounts are listed separately and checked against the seller's limit. Inspect current amendments before relying on the original PDF. The reader identified all 110 relevant GeM links selected by the PDF annotation cross-check. Link discovery is separate from successful download and OCR. Some attachments were unavailable or incomplete. No paid model inference ran in this sample.

A separate CSV check found 34 item rows adding to 13,889 units against a printed total of 14,139. The interface preserves both totals and excludes the bid from strong matches. The public sample is separate from the live model acceptance gates.

## Cloud verification

The [branch checks](https://github.com/PrathamGarg1/gem-tender-match/actions?query=branch%3Acodex%2Frelease-qa) run against GitHub-hosted runners. Confirm the commit SHA before using the result.

- Python runs unit and integration tests with Tesseract, a pinned embedding model and Litestream. TypeScript builds the shared packages, runs both end-to-end tests including the generated API client, then checks the browser journeys.
- The image jobs build on amd64 and the production arm64 architecture. Each container runs without external networking and checks API startup, readiness before a catalog exists, worker status, admin assets, OCR languages and an actual local query embedding.
- Pushes also build Android and iOS for virtual phones with an offline API address. Android uses a temporary signing key, verifies both APK and AAB signatures, then opens home and a settings deep link. The test checks the foreground window and a fresh UI dump for each screen. Before installation, a specific Android Launcher3 unresponsive dialog allows one restart of the launcher. Repeated hangs and app failures fail the job. The iOS simulator checks the rendered search screen. Neither virtual phone job uses production credentials or uploads binaries. The store signing, real API and push checks below remain separate.

## Before the next rollout

1. Verify a designated Cognito administrator, MFA, callback, logout and API access enforcement in the target environment. Verify Android signing fingerprints, the Apple team identifier and SNS configuration. Check Bedrock input logging and retention.
2. Verify a fresh backup by restoring to a separate database. Rehearse migrations and rollback. Apply the named IAM and load balancer settings before rolling out the compatible backend image. Preserve the existing search index.
3. Run the deployment smoke test, verify catalog freshness, compare both clients, and check closed bids and retries. Production starts with 10 checks and can expand to 30. Browse can still return 50. Confirm the permitted budget before live model validation.
4. Complete [the live validation gates](validation-templates.md) with approved model use and manual evidence checks. Verify signed Android and iOS builds on devices, including cold-start links, notification opt-out, background delivery and resume.
5. Check alarms, restore status and rollback readiness before promotion. See [operations](operations.md) and [deployment](aws-deployment.md). A passing CI run alone does not approve a release.
