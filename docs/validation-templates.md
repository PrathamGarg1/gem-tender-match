# Live validation templates (Gate A and Gate B)

Both gates run against the deployed ap-south-1 stack with explicit owner approval. They use
real GeM tenders and Bedrock, so they cost a small amount of Bedrock usage (Gate B is roughly
50 extraction calls). Copy the relevant section into `docs/validation-report.md` and fill it in.
Record only what was observed; leave a cell empty rather than guessing.

## Collecting the measured figures

Run approved analyses from the app. The deployment smoke test only browses. List the bid numbers in a
file and run the read-only report inside the container:

```bash
# bids.txt: one bid number per line, e.g. GEM/2026/B/1234567
scripts/deploy/validation_report.sh bids.txt > gate-b.json
```

It prints JSON with read states, attachment counts, file types, native-text versus OCR pages,
unsupported model claims dropped, token usage, median/p95/max read time, retries and failures,
plus one row per tender. The report contains no search text or preferences: there are none to
report.

## Gate A: five real tenders

Date (IST):  Run by:  Image tag:  Index version:

Pick five current open tenders: at least one with buyer attachments, one with a BoQ
spreadsheet, one scanned PDF if available, and an RA (reverse auction) whose main PDF is the
parent bid, if one is open.

| # | Bid number | List bid number and end time match GeM? | Main PDF correct (RA parent where relevant)? | URI annotations in PDF | Attachments read / failed (reason) | EMD | ePBG | Startup | MSE | Every evidence ID exists and supports the claim? | OCR failures visible? | Found by item query (query used, position) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | | | | | | | | | | | | |
| 2 | | | | | | | | | | | | |
| 3 | | | | | | | | | | | | |
| 4 | | | | | | | | | | | | |
| 5 | | | | | | | | | | | | |

For EMD, ePBG, Startup and MSE write the app value, the labelled PDF line and "match" or
"mismatch". For URI annotations, open the main PDF, list every link and confirm that each
relevant one appears in the tender's attachment list.

Measured (from `validation_report.sh`):

- Read states:
- Attachments expected / read / failed:
- File types:
- Native text pages / OCR pages / OCR failed:
- Unsupported claims dropped:
- Read time median / p95:
- Retries / failed reads:

Result: pass / fail. Notes:

## Gate B: fifty real tenders

Date (IST):  Run by:  Image tag:  Index version:

Use about 50 open tenders across several categories (goods and services, high value, custom
items, scanned and native PDFs). Repeat the Gate A checks on every tender, then report:

| Measure | Value | Source |
|---|---|---|
| Tenders read / not read | | report `tenders_read`, `tenders_not_read` |
| Attachment discovery count (expected / read / failed) | | report `attachments` |
| File type distribution | | report `file_types` |
| Native-text versus OCR pages (OCR failed) | | report `pages` |
| Rule accuracy by field: EMD, ePBG, Startup, MSE (correct / checked) | | manual, against labelled PDF lines |
| AI unsupported-claim count (dropped by validator; plus any found by hand) | | report `ai.unsupported_claims_dropped` and manual review |
| Median / p95 processing time per tender | | report `duration_ms` |
| Retry and failure count, by error code | | report `retries` |
| Relevant attachments missed (found by manual inspection) | must be 0 | manual |
| Bedrock input / output tokens | | report `ai` |

Rule accuracy detail:

| Field | Correct | Wrong | Not found but present in PDF | Notes |
|---|---|---|---|---|
| EMD amount and exemption | | | | |
| ePBG percentage | | | | |
| Startup relaxation | | | | |
| MSE relaxation | | | | |

Result: pass / fail. Production readiness is declared only when Gate B passes with no missed
relevant attachment and no wrong labelled rule.
