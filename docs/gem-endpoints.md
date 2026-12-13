# GeM public endpoints (external contract)

These endpoints were live-verified by the owner on 12 December 2026 (48,504 open rows, `start` 0, 10 documents on page 1). GeM publishes no stable API documentation, so treat this as a contract that can change. All parsing sits behind typed adapters (`app/gem/listing.py`, `app/gem/client.py`, `app/documents/`) and is covered by schema-drift tests. When an endpoint fails, the system reports it; it never invents another endpoint.

From the build machine's cloud egress, `bidplus.gem.gov.in` resets TLS connections (`SSL_ERROR_SYSCALL`). The owner sees the same from his machine, so GeM likely blocks these egress ranges. Live probes are therefore a deferred check, to be run from the ap-south-1 EC2 instance (Elastic IP) or another Indian egress after deployment. Run `scripts/deploy/gem_probe.sh` (which runs `python -m app.gem.probe --pdf` inside the deployed container through SSM) and record the result in `docs/validation-report.md`.

## 1. Open tender list

```
POST https://bidplus.gem.gov.in/all-bids-data
Content-Type: application/x-www-form-urlencoded; charset=UTF-8
```

Session (browser flow, verified from the ap-south-1 instance on 13 December 2026):

1. `GET https://bidplus.gem.gov.in/all-bids` with browser `Accept` and `Accept-Language` headers. The response sets the session cookies (`csrf_gem_cookie`, `ci_session` and F5 `TS*` cookies), which the shared HTTP client keeps in its cookie jar. The page's `loadBids()` passes the CSRF token inline as `'csrf_bd_gem_nk': '<32 hex>'`. The token equals the `csrf_gem_cookie` value (CodeIgniter double-submit).
2. `POST /all-bids-data` with the jar cookies and the token.

The token is reused for 15 minutes (the cookie lives 1200 s) across all list clients sharing the HTTP client. On `403`, `html_response` or a login page it is refreshed once before the request fails. If the page yields no token, the `csrf_gem_cookie` value is used. If there is no cookie either, the placeholder `dummy` is sent as both cookie and form value; GeM accepted that on 13 December 2026. The session page loads GeM's bot-defense script and is not run through the bot-page check, so it cannot open the circuit breaker. Only the token is read from it.

Required headers on the POST:

| Header | Value |
|---|---|
| Accept | `application/json, text/javascript, */*; q=0.01` |
| Content-Type | `application/x-www-form-urlencoded; charset=UTF-8` |
| Cookie | from the cookie jar (never hand-written) |
| Origin | `https://bidplus.gem.gov.in` |
| Referer | `https://bidplus.gem.gov.in/all-bids` |
| X-Requested-With | `XMLHttpRequest` |
| User-Agent | `GEM_USER_AGENT`, default `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36` |

Form fields: `payload=<compact JSON>` and `csrf_bd_gem_nk=<session token>`.

The response is JSON but is labelled `Content-Type: text/html; charset=UTF-8`. The client therefore decides by body, not header: a body that parses as a JSON object or array is never treated as HTML, a login page or a bot page (`looks_like_json` in `app/gem/http.py`), and the list request passes `expect_json=True`. A non-JSON body still goes through the bot, login and HTML checks.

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
