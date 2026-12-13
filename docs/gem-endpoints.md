# GeM public endpoints (external contract)

These endpoints were live-verified by the owner on 12 December 2026 (48,504 open rows, `start` 0, 10 documents on page 1). GeM publishes no stable API documentation, so treat this as a contract that can change. All parsing sits behind typed adapters (`app/gem/listing.py`, `app/gem/client.py`, `app/documents/`) and is covered by schema-drift tests. When an endpoint fails, the system reports it; it never invents another endpoint.

From the build machine's cloud egress, `bidplus.gem.gov.in` resets TLS connections (`SSL_ERROR_SYSCALL`). The owner sees the same from his machine, so GeM likely blocks these egress ranges. Live probes are therefore a deferred check, to be run from the ap-south-1 EC2 instance (Elastic IP) or another Indian egress after deployment. Run `scripts/deploy/gem_probe.sh` (which runs `python -m app.gem.probe --pdf` inside the deployed container through SSM) and record the result in `docs/validation-report.md`.

## 1. Open tender list

```
POST https://bidplus.gem.gov.in/all-bids-data
Content-Type: application/x-www-form-urlencoded; charset=UTF-8
```

Required headers:

| Header | Value |
|---|---|
| Accept | `application/json, text/javascript, */*; q=0.01` |
| Content-Type | `application/x-www-form-urlencoded; charset=UTF-8` |
| Cookie | `csrf_gem_cookie=dummy` |
| Origin | `https://bidplus.gem.gov.in` |
| Referer | `https://bidplus.gem.gov.in/all-bids` |
| X-Requested-With | `XMLHttpRequest` |
| User-Agent | `GEM_USER_AGENT`, default `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36` |

No login, bootstrap GET or session is needed. GeM checks that the CSRF form value matches the cookie; the working public value is `dummy`.

Form fields: `payload=<compact JSON>` and `csrf_bd_gem_nk=dummy`.

Full-walk payload (page is one-based):

```json
{"page":1,"param":{"searchBid":"","searchType":"fullText"},"filter":{"bidStatusType":"ongoing_bids","byType":"all","highBidValue":"","byEndDate":{"from":"","to":""},"sort":"Bid-End-Date-Oldest"}}
```

- Newest first: same shape with `"sort":"Bid-Start-Date-Latest"`.
- Exact bid lookup: page 1 with `"param":{"searchBid":"GEM/....","searchType":"fullText"}`.

Response paths: `body.response.response.docs`, `.numFound` and `.start`. Pages hold 10 rows. The walk continues until the unique rows seen reach the latest `numFound`, or a page is empty. `numFound` is re-read on every page and rows are deduplicated by normalized bid number.

Normalization (`normalize_row`). Fields may be scalars or one-element arrays; unknown fields are ignored; a missing bid number is skipped and counted as a schema error.

| Stored | GeM source |
|---|---|
| bid_number | `b_bid_number`, escaped slashes replaced, upper-cased |
| title | `bbt_title`, else `b_category_name`, else `bd_category_name` |
| category | `b_category_name`, else `bd_category_name` |
| b_id | `id`, else `b_id` |
| parent_b_id | `b_id_parent` |
| quantity | `b_total_quantity` |
| ministry | `ba_official_details_minName` |
| department | `ba_official_details_deptName` |
| end_at | `final_end_date_sort` (UTC ISO-8601; see note) |
| goods | `b_type == 0` |
| custom_item | `b_is_custom_item` |
| high_value | `is_high_value` |

Note on `end_at`: values with an explicit `Z` or offset are trusted as given, and naive values are read as Asia/Kolkata. If live Gate A shows that GeM's `Z` values are really IST wall-clock times, set `GEM_END_DATE_Z_IS_IST=true`.

## 2. Main tender PDF

```
GET https://bidplus.gem.gov.in/showbidDocument/{b_id}
Accept: application/pdf,*/*
Referer: https://bidplus.gem.gov.in/all-bids
```

The response is valid only when the body starts with `%PDF`. If it is empty or not a PDF (reverse-auction rows), the reader tries `parent_b_id`, then an exact bid lookup to find `b_id_parent`, then `showbidDocument/{parent}`. HTML is never passed to a parser.

## 3. Attachments

There is no attachment-list endpoint. Attachments are the URI annotations (`page.get_links()`) on every page of the main PDF, in page order, deduplicated by exact URL. Only HTTPS URLs on approved GeM hosts are kept: `bidplus`, `fulfilment`, `mkp`, `assets-bg`, `admin`, `gem.gov.in`, plus other `*.gem.gov.in` hosts that resolve only to public IPs. Userinfo, other schemes, other ports, IP literals, localhost and private destinations are rejected, and every redirect target is revalidated. Skipped as standard documents: `gtc/pdfByDate`, `downloadOmppdfile`, `showCatalogue`, `/bidsla/`.

## 4. Limits and circuit breaking

| Host family | Request starts | In flight |
|---|---|---|
| bidplus.gem.gov.in | 2/s | 4 |
| fulfilment.gem.gov.in | 2/s | 4 |
| mkp.gem.gov.in | 2/s | 4 |
| other GeM hosts | 2/s | 2 |

Interactive analysis traffic waits ahead of the catalog walk. Timeouts and HTTP 429/500/502/503/504 get short jittered inline retries, then job-level retries at about 1 minute, 10 minutes and 1 hour (`RETRY_DELAYS_S`). An HTML bot, CAPTCHA or access-denied page, even with HTTP 200, opens that host family's circuit for `GEM_CIRCUIT_COOLDOWN_S` (default 30 minutes). Other hosts continue, and CAPTCHAs are never bypassed.
