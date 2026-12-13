"""Measured figures for the live Gate A and Gate B validation reports.

Reads the database read-only and prints JSON. It reports only what the backend stored about
tender reads (bid numbers are public GeM identifiers); manual checks such as rule accuracy
against the PDF are filled in by a person using docs/validation-templates.md.

    python -m app.ops.validation [--db app.db] [--bids bids.txt] [--part summary|tenders]

`--part tenders` prints one compact JSON line per tender, so long reports can be fetched in
chunks through SSM, which truncates command output at 24,000 characters.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from app.jobs.service import READ_KIND


def _percentile(values: list[int], pct: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(pct / 100 * len(ordered) + 0.5) - 1))
    return ordered[index]


def _where(bids: list[str] | None, column: str = "bid_number") -> tuple[str, list[str]]:
    if not bids:
        return "", []
    return f" WHERE {column} IN ({','.join('?' * len(bids))})", list(bids)


def gate_report(conn: sqlite3.Connection, bids: list[str] | None = None) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    where, params = _where(bids)
    reads = conn.execute(f"SELECT * FROM tender_reads{where} ORDER BY bid_number", params).fetchall()
    files = conn.execute(
        f"SELECT bid_number, role, file_type, status, error_code, native_text_units, ocr_units, "
        f"ocr_failed_units FROM tender_files{where}",
        params,
    ).fetchall()
    lease_where, lease_params = _where(bids, "subject")
    lease_where = (lease_where + " AND" if lease_where else " WHERE") + " kind = ?"
    leases = conn.execute(
        f"SELECT status, attempt_count, last_error_code FROM work_leases{lease_where}",
        [*lease_params, READ_KIND],
    ).fetchall()

    durations = [r["duration_ms"] for r in reads if r["duration_ms"] is not None]
    attachments = [f for f in files if f["role"] == "attachment"]
    tenders: list[dict[str, Any]] = []
    dropped_total = 0
    for r in reads:
        meta = json.loads(r["warnings_json"]) if r["warnings_json"] else {}
        dropped = int(meta.get("unsupported_claims_dropped", 0))
        dropped_total += dropped
        own = [f for f in files if f["bid_number"] == r["bid_number"]]
        tenders.append(
            {
                "bid_number": r["bid_number"],
                "state": r["state"],
                "error_code": r["error_code"],
                "attachments_expected": r["attachments_expected"],
                "attachments_read": r["attachments_read"],
                "files": len(own),
                "native_text_units": sum(f["native_text_units"] or 0 for f in own),
                "ocr_units": sum(f["ocr_units"] or 0 for f in own),
                "ocr_failed_units": sum(f["ocr_failed_units"] or 0 for f in own),
                "ocr_incomplete": bool(r["ocr_incomplete"]),
                "model_input_truncated": bool(r["model_input_truncated"]),
                "unsupported_claims_dropped": dropped,
                "input_tokens": r["input_tokens"],
                "output_tokens": r["output_tokens"],
                "duration_ms": r["duration_ms"],
            }
        )

    missing = sorted(set(bids or []) - {r["bid_number"] for r in reads})
    return {
        "tenders_requested": len(bids) if bids else None,
        "tenders_read": len(reads),
        "tenders_not_read": missing,
        "read_states": dict(Counter(r["state"] for r in reads)),
        "attachments": {
            "expected": sum(r["attachments_expected"] or 0 for r in reads),
            "read": sum(r["attachments_read"] or 0 for r in reads),
            "discovered_files": len(attachments),
            "by_status": dict(Counter(f["status"] for f in attachments)),
            "errors": dict(Counter(f["error_code"] for f in attachments if f["error_code"])),
        },
        "file_types": dict(Counter(f["file_type"] or "unknown" for f in files)),
        "pages": {
            "native_text": sum(f["native_text_units"] or 0 for f in files),
            "ocr": sum(f["ocr_units"] or 0 for f in files),
            "ocr_failed": sum(f["ocr_failed_units"] or 0 for f in files),
            "tenders_ocr_incomplete": sum(1 for r in reads if r["ocr_incomplete"]),
        },
        "ai": {
            "unsupported_claims_dropped": dropped_total,
            "model_input_truncated": sum(1 for r in reads if r["model_input_truncated"]),
            "input_tokens": sum(r["input_tokens"] or 0 for r in reads),
            "output_tokens": sum(r["output_tokens"] or 0 for r in reads),
        },
        "duration_ms": {
            "median": int(statistics.median(durations)) if durations else None,
            "p95": _percentile(durations, 95),
            "max": max(durations) if durations else None,
        },
        "retries": {
            "extra_attempts": sum(max(0, row["attempt_count"] - 1) for row in leases),
            "failed": sum(1 for row in leases if row["status"] == "failed"),
            "error_codes": dict(Counter(row["last_error_code"] for row in leases if row["last_error_code"])),
        },
        "tenders": tenders,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--db", type=Path, default=os.environ.get("DATABASE_PATH"))
    parser.add_argument("--bids", type=Path, help="file with one bid number per line; default all reads")
    parser.add_argument("--part", choices=("all", "summary", "tenders"), default="all")
    args = parser.parse_args(argv)
    if args.db is None:
        parser.error("--db is required when DATABASE_PATH is not set")
    bids = None
    if args.bids:
        bids = [line.strip() for line in args.bids.read_text().splitlines() if line.strip()]
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    try:
        report = gate_report(conn, bids)
    finally:
        conn.close()
    if args.part == "tenders":
        for tender in report["tenders"]:
            sys.stdout.write(json.dumps(tender, separators=(",", ":")) + "\n")
        return 0
    if args.part == "summary":
        del report["tenders"]
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
