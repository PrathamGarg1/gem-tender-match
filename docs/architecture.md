# How OnBusiness Tenders works

**The seller controls when document analysis starts.** Opening the app or typing “RO plant” searches a local catalog. Tapping **Find my best matches** starts document checks. The seller can fill in preferences while the worker reads the bids. After confirmation the app shows up to five recommendations with reasons, limits and links to the original evidence.

For test results and deployment checks see [release readiness](release-readiness.md).

## One request from start to finish

1. **Refresh the catalog.** The existing worker checks each minute whether the production refresh is due. It starts at or after 05:00 IST by default and catches up after a restart. A successful manual refresh after that time also counts. The current catalog stays available while new GeM listing pages are staged. Only new or changed embedding inputs need work. Publication checks the row counts, commits the database version and swaps the vector matrix. A failed run preserves the last published version. Between full runs, production checks recent starts and imminent closings every five minutes. Each check scans at most 220 start pages and 40 closing pages and revisits up to 160 elapsed deadlines for extensions. Busy periods, GeM throttling and changes outside those windows can leave a gap until the next check or full reconciliation. Partial pages never close absent listings. SQLite and its backup preserve incremental generations. Full runs also archive the vector snapshot in object storage.
2. **Find candidates.** The mobile app and admin preview use the same browse-only search. A complete GeM bid or reverse auction number looks up one open listing by its primary key. For product searches, SQLite FTS5 matches keywords in title and category. A locally installed BGE small model embeds the query and compares it to the existing normalized title and category vectors. Weighted reciprocal rank fusion combines the first 200 results from each list, with 45% lexical and 55% vector weight. It returns up to 50 open, unexpired bids. If the database version and matrix briefly disagree, the query uses current keyword results alone. This step makes zero document or Bedrock requests.
3. **Read on demand.** The explicit analysis action creates a job using a retry key. Production starts with 10 candidates. If fewer than five strong matches survive, it checks another 10, up to 30 in all. The local demonstration exercises all 50 in one batch. A durable queue shares work by bid and reuses current reads. The phone presents optional questions while this runs. A deep link to an unanswered draft asks the seller to finish it. It cannot silently reuse a different profile.
4. **Extract evidence.** The worker downloads the main PDF and discovers buyer attachments through URI annotations. It checks the destination and file limits. PyMuPDF extracts native text. Pages with insufficient text go to English and Hindi Tesseract OCR, except for a verified empty final sheet on an otherwise native-text document. DOCX, XLSX, CSV, TSV and plain text also have local readers. Each line gets a source ID and page, sheet, cell or row information where available.
5. **Understand the bid.** Deterministic rules parse labelled EMD, ePBG, turnover, experience, Startup and MSE terms. A separate table parser extracts items, quantities, units and delivery days. The extraction request to Bedrock contains numbered text lines from this bid, including attachments. It sends neither PDF bytes nor the seller profile. Limits are 40,000 characters per source and 96,000 total. Important conditions and the main header have priority. The reader validates claims against the lines actually supplied. The source viewer lets a seller inspect them. A disagreement between a listing deadline and the printed date, or between a printed quantity and a complete same-unit table, shows both values and prevents a strong match. An original bid document may predate a subsequent extension or reverse auction. Missing-file diagnostics stay internal.
6. **Compare the shortlist.** After the batch settles, the phone sends this job's answers with its private token to the rank endpoint. The server applies known eligibility constraints first. For newly confirmed forms the phone also supplies the search words, even when the optional answers are empty. Older jobs retain their original sharing scope. Bedrock gets the confirmed inputs and compact summaries with the search position and cited excerpts from eligible bids. This is a comparison across candidates, separate from vector search and document extraction. The server filters unsupported claims and checks for closed or revised bids again before returning up to five. An older client can read the first three via the compatibility field. If ranking is unavailable, the app labels an eligibility-filtered search order without invented scores. Admission limits can still pause new analysis jobs.
7. **Resume.** The phone polls in the foreground and pauses in the background. The server keeps reading and can send a generic notification through SNS. A completed shortlist in app memory is rechecked on reopen or resume with a status request. A local timer removes expired matches. Reopening after a cold app restart may need another rank request. Analysis access expires after 24 hours.

## Handling partial scans

An otherwise text-based PDF can end with a blank page or only its final page number and thin table borders. The reader checks the visible objects, page position and annotations before skipping OCR on that sheet. Scanned images, links, short terms and interior pages continue through the normal checks.

OCR keeps normal A4 and legal sheets at 300 DPI. Larger drawings are reduced before rendering to stay within 12 million pixels and 8,192 pixels per side. Reduced pages count as partial. Each Tesseract process has a time limit of 15 seconds for orientation or 45 seconds for text recognition. A timeout leaves the page unreadable and stops retries on that page.

If regular OCR fails on a dark photo, the reader corrects uneven lighting on a reduced copy and attempts one extra local pass. Only high-confidence lines from that pass can become evidence. The document remains partial even if every page yields some text. A partial bid cannot receive a strong match label.

Fresh reads retain the usual cache lifetime. At the next requested analysis following expiry, a partial file saved by the old reader gets one fresh download even if the upstream file has the same ETag. Subsequent partial reads carry the OCR version in the text object key and can use normal conditional requests again. Complete files retain their existing keys. The existing rules for reusing a model result still require matching input and model identity.

## Parallel work and cost controls

| Work | Default behaviour |
| --- | --- |
| Catalog pages | Starts with four concurrent requests and adapts up to 20, backing off when GeM throttles |
| Tender reads | Up to 10 active workflows across jobs. The remaining candidates wait in SQLite |
| Document parsing | When the remaining byte allowance covers two whole files, two buyer files can download in parallel per bid. At most ten buyer files download at once by default. Each download has a 180 second time limit including retries. Native PDF parsing and link discovery share one thread. OCR can use four separate processes |
| Bedrock | Up to eight concurrent requests. The current model is `openai.gpt-oss-120b-1:0` in us-east-1. Extraction and ranking use different instructions. A malformed response can require repair |
| Reuse | A read can be reused for 24 hours for the same revision. After revalidation, a previously validated result can be reused when the document inputs, prompt and model match |
| Limits | Per-client admission, queue ceilings, token reservations and daily counters bound work. The current process can reuse the same rank response for five minutes. The seller form is never written to the server database |

## What is stored where

| Location | Contents |
| --- | --- |
| Phone secure storage | Up to eight recent searches, preferences, up to five job records, job-specific answers, expiry, access keys and push registration references |
| Phone or browser memory | The phone keeps completed matches in memory during a session. The web app keeps the profile, history and analysis keys in the current tab until reload |
| EC2 data volume in Mumbai | SQLite WAL for listing metadata, FTS5, embedding rows, tender files and revisions, structured reads, cited facts, work leases, job candidate order, token digests, usage and retention data |
| Private S3 bucket in Mumbai | Compressed extracted text and tables, versioned search index artifacts and SQLite backup replicas. Downloaded PDFs are temporary inputs |
| API memory | Loaded search matrix, rate counters, in-flight answer data and a bounded cache of ranking results. The database contains no seller profile table |
| AWS services | Cognito protects administrative operations. SNS can manage delivery endpoints when notifications are configured. Bedrock processes selected evidence and ranking inputs in us-east-1 |

## Deployment boundaries

The Expo seller app and React dashboard share the generated API contract and design tokens. A single Uvicorn process runs FastAPI and the job worker. SQLite writes and the in-memory search index assume one serving process. Adding instances would require shared locks and coordinated index updates.

The public dashboard shows the catalog count, version, freshness and a search preview. Its public response omits run history and active job details. Publishing, rebuilding, cancellation and viewing run history require a Cognito access token with the `admins` group. Local fixtures use a loopback owner identity.

See [operations](operations.md) for backup and recovery, [privacy](privacy.md) for retention, and [local development](local-development.md) for reproducible tests.
