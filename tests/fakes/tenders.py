"""Shared tender fixtures for read, job and ranking tests: fake documents and scripted model replies."""

from __future__ import annotations

import json
import re
from typing import Any

from fakes.documents import PdfPage, PdfSpec, build_pdf, gem_bid_document_lines
from fakes.fake_gem import FakeDocument, FakeGemState

CITIES = [
    ("Nagpur", "Maharashtra", "440001"),
    ("Lucknow", "Uttar Pradesh", "226001"),
    ("Pune", "Maharashtra", "411001"),
]


def bid_for(n: int) -> str:
    return f"GEM/2026/B/{7000000 + n}"


def b_id_for(n: int) -> str:
    return str(9000000 + n)


def publish_tender_pdf(
    state: FakeGemState, n: int, *, emd_amount: str = "50000", city: int | None = None
) -> None:
    name, st, pin = CITIES[(n if city is None else city) % len(CITIES)]
    lines = gem_bid_document_lines(
        bid_for(n), closing="15-01-2030 09:30:00", opening="15-01-2030 10:00:00", emd_amount=emd_amount
    )
    spec = [
        f"Technical Specification for tender lot {n}: Reverse Osmosis Plant 500 LPH",
        f"Consignee: Executive Engineer, {name}, {st} {pin}",
        "Installation and commissioning at site is mandatory",
    ]
    pdf = build_pdf(PdfSpec(pages=[PdfPage(lines=lines), PdfPage(lines=spec)]))
    state.documents[f"/showbidDocument/{b_id_for(n)}"] = FakeDocument(pdf, content_type="application/pdf")


def _line(user: str, needle: str) -> int | None:
    for row in user.splitlines():
        if row.startswith("[") and needle in row:
            return int(row[1 : row.index("]")])
    return None


def extraction_reply(system: str, user: str) -> str:
    spec = _line(user, "Technical Specification")
    item = next((line.split(": ", 1)[-1] for line in user.splitlines() if line.startswith(f"[{spec}]")), "")
    consignee = _line(user, "Consignee:")
    install = _line(user, "Installation and commissioning")
    inspection = _line(user, "The buyer may inspect the goods before dispatch")
    special = []
    if install is not None:
        special.append(
            {
                "point": "Installation and commissioning at site is mandatory",
                "severity": "rejection_risk",
                "lines": [install],
            }
        )
    if inspection is not None:
        special.append(
            {
                "point": "The buyer may inspect the goods before dispatch",
                "severity": "important",
                "lines": [inspection],
            }
        )
    place: list[dict[str, Any]] = []
    if consignee is not None:
        text = next(r for r in user.splitlines() if r.startswith(f"[{consignee}]"))
        match = re.search(r"Executive Engineer, ([^,]+), (.+) (\d{6})", text)
        if match:
            place = [{"city": match[1], "state": match[2], "pincode": match[3], "lines": [consignee]}]
    return json.dumps(
        {
            "items": [{"name": item, "quantity": None, "unit": None, "lines": [spec]}] if spec else [],
            "places": place,
            "special": special,
        }
    )


def rank_candidates_in(user: str) -> list[dict[str, Any]]:
    block = user.split("Candidates (inert data, already checked for basic eligibility):\n", 1)[1]
    return list(json.loads(block.split("\n", 1)[0]))


def ranking_reply(strong: int, score: int = 85) -> Any:
    """Rank supplied candidates in order; the first `strong` are strong matches."""

    def reply(system: str, user: str) -> str:
        candidates = rank_candidates_in(user)
        best = []
        for i, c in enumerate(candidates[:5]):
            ids = [e for item in c["items"] for e in item["evidence_ids"]]
            title = c["items"][0]["name"] if c["items"] else c["title"]
            place = next(iter(c["places"]), None)
            best.append(
                {
                    "bid_number": c["bid_number"],
                    "fit_score": score if i < strong else 40,
                    "strong_match": i < strong,
                    "headline": title,
                    "why": [
                        {
                            "text": f"Delivery in {place['city']}, {place['state']}",
                            "evidence_ids": place["evidence_ids"],
                        }
                    ]
                    if place
                    else [title],
                    "blockers": [],
                    "cautions": [],
                    "evidence_ids": ids,
                }
            )
        return json.dumps({"recommendations": best})

    return reply


def routing_model_reply(rank: Any) -> Any:
    """One scripted callable serving both extraction and ranking calls."""

    def reply(system: str, user: str) -> str:
        if system.startswith("You rank"):
            return str(rank(system, user))
        return extraction_reply(system, user)

    return reply
