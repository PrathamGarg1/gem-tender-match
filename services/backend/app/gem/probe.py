"""Read-only GeM contract probe: one list request and, optionally, one main tender PDF.

Run on the deployed instance, where GeM accepts the Elastic IP, through SSM:

    docker exec onbusiness-gem python -m app.gem.probe --pdf

It goes through the same URL policy, rate limiter and parsers as the application, prints
counts and the shape checks only, stores nothing and exits non-zero on any contract break.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict, dataclass, field

from app.config.settings import Settings
from app.documents.links import discover
from app.gem.client import GemListClient, SchemaDriftError
from app.gem.http import FetchError, GemHttp
from app.gem.limiter import Priority
from app.gem.listing import normalize_row


@dataclass
class ProbeResult:
    ok: bool = False
    num_found: int | None = None
    start: int | None = None
    docs_on_page: int | None = None
    rows_normalized: int | None = None
    rows_with_end_at: int | None = None
    rows_with_b_id: int | None = None
    sample_bid_number: str | None = None
    pdf_checked: bool = False
    pdf_bytes: int | None = None
    pdf_attachment_links: int | None = None
    pdf_standard_links_skipped: int | None = None
    problems: list[str] = field(default_factory=list)


async def probe(http: GemHttp, *, fetch_pdf: bool) -> ProbeResult:
    result = ProbeResult()
    lister = GemListClient(http)
    try:
        page = await lister.page(1, priority=Priority.INTERACTIVE)
    except SchemaDriftError as exc:
        result.problems.append(f"list schema drift: {exc}")
        return result
    except FetchError as exc:
        result.problems.append(f"list request failed: {exc.code}")
        return result

    rows = [r for r in (normalize_row(d) for d in page.docs) if r is not None]
    result.num_found = page.num_found
    result.start = page.start
    result.docs_on_page = len(page.docs)
    result.rows_normalized = len(rows)
    result.rows_with_end_at = sum(1 for r in rows if r.end_at)
    result.rows_with_b_id = sum(1 for r in rows if r.b_id)
    result.sample_bid_number = rows[0].bid_number if rows else None
    if page.num_found <= 0 or not page.docs:
        result.problems.append("list returned no open tenders")
    if len(rows) != len(page.docs):
        result.problems.append(f"{len(page.docs) - len(rows)} rows without a bid number")
    if rows and result.rows_with_end_at != len(rows):
        result.problems.append("some rows have no parseable end date")

    with_id = next((r for r in rows if r.b_id), None)
    if fetch_pdf and with_id is not None:
        base = http.settings.gem_bidplus_base_url.rstrip("/")
        try:
            fetched = await http.fetch(
                f"{base}/showbidDocument/{with_id.b_id}",
                headers={"Accept": "application/pdf,*/*", "Referer": f"{base}/all-bids"},
                priority=Priority.INTERACTIVE,
            )
        except FetchError as exc:
            result.problems.append(f"main PDF request failed: {exc.code}")
        else:
            result.pdf_checked = True
            result.pdf_bytes = len(fetched.body)
            if not fetched.body.startswith(b"%PDF"):
                result.problems.append("main document is not a PDF (reverse-auction rows need the parent)")
            else:
                links = discover(fetched.body, http.policy)
                result.pdf_attachment_links = len(links.candidates)
                result.pdf_standard_links_skipped = len(links.skipped_standard)

    result.ok = not result.problems
    return result


async def _run(fetch_pdf: bool) -> ProbeResult:
    http = GemHttp(Settings())
    try:
        return await probe(http, fetch_pdf=fetch_pdf)
    finally:
        await http.aclose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only GeM contract probe")
    parser.add_argument("--pdf", action="store_true", help="also fetch one main tender PDF")
    args = parser.parse_args(argv)
    result = asyncio.run(_run(args.pdf))
    print(json.dumps(asdict(result), indent=2))
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
