"""A varied demo catalog for the local stack and the end-to-end test. Test and local use only.

Tenders span several product families so search ranking is meaningful, and their bid
documents carry the lines the scripted model reads (specification, consignee, installation).
Every fourth tender links a BoQ spreadsheet as an attachment.
"""

from __future__ import annotations

from fakes.documents import PdfPage, PdfSpec, build_pdf, build_xlsx, gem_bid_document_lines
from fakes.fake_gem import FakeDocument, FakeGemState, make_doc
from fakes.tenders import CITIES, b_id_for, bid_for

FAMILIES: list[tuple[str, str, str]] = [
    ("Reverse Osmosis Plant 500 LPH", "Water Purification Plant", "Reverse Osmosis Plant (Q2)"),
    ("Solar LED Street Light 12W", "Solar Street Lighting System", "Solar Street Light (Q3)"),
    ("CCTV Camera Surveillance System", "Surveillance Camera", "CCTV Camera (Q2)"),
    ("Online UPS 5 KVA with battery", "Uninterruptible Power Supply", "Online UPS (Q2)"),
    ("Office Chair High Back Revolving", "Office Furniture", "Office Chair (Q2)"),
    ("Water Cooler with Purifier 150 L", "Water Cooler", "Water Cooler (Q2)"),
]


def seed_demo_catalog(state: FakeGemState, base_url: str, *, per_family: int = 6) -> int:
    """Add tenders and their documents to the fake GeM state. Returns the number added."""
    n = len(state.docs)
    for round_ in range(per_family):
        for family, (title, category, item_category) in enumerate(FAMILIES):
            name, region, pin = CITIES[(n + family) % len(CITIES)]
            day = 10 + (n % 18)
            state.docs.append(
                make_doc(
                    n,
                    f"{title} lot {round_ + 1}",
                    category,
                    end_at=f"2030-01-{day:02d}T09:30:00Z",
                    quantity=2 + (n % 7),
                )
            )
            spec = [
                f"Technical Specification for tender lot {n}: {title}",
                f"Consignee: Executive Engineer, {name}, {region} {pin}",
                "Installation and commissioning at site is mandatory",
                "The buyer may inspect the goods before dispatch",
            ]
            links: list[str] = []
            if n % 4 == 0:
                path = f"/upload/boq-{n}.xlsx"
                links.append(f"{base_url}{path}")
                boq = build_xlsx(
                    {
                        "BoQ": [
                            [
                                "Item Number",
                                "Item Title",
                                "Item Quantity",
                                "Unit of Measure",
                                "Delivery Period (In number of days)",
                            ],
                            [1, title, 2 + (n % 7), "Nos", 30],
                        ]
                    }
                )
                state.documents[path] = FakeDocument(
                    boq, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )
            lines = gem_bid_document_lines(
                bid_for(n),
                closing=f"{day:02d}-01-2030 09:30:00",
                opening=f"{day:02d}-01-2030 10:00:00",
                emd_amount=str(25000 + 5000 * (n % 5)),
                quantity=str(2 + (n % 7)),
                category=item_category,
            )
            pdf = build_pdf(PdfSpec(pages=[PdfPage(lines=lines), PdfPage(lines=spec, links=links)]))
            state.documents[f"/showbidDocument/{b_id_for(n)}"] = FakeDocument(
                pdf, content_type="application/pdf"
            )
            n += 1
    return per_family * len(FAMILIES)
