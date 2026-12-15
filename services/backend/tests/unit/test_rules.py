from __future__ import annotations

from typing import Any

import pytest
from fakes.documents import gem_bid_document_lines

from app.ai.evidence import build_evidence
from app.documents.model import SourceDocument, SourceLine
from app.rules.labels import extract_rules

BID = "GEM/2026/B/7000001"


def rules_for(lines: list[str]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    doc = SourceDocument(
        "f0",
        "main",
        0,
        "https://bidplus.gem.gov.in/showbidDocument/1",
        None,
        "pdf",
        "extracted",
        [SourceLine(text=t, page=1) for t in lines],
    )
    evidence = build_evidence([doc])
    requirements, conflicts = extract_rules(evidence.for_source(0))
    return {r["key"]: r for r in requirements}, conflicts


def test_standard_bilingual_document() -> None:
    rules, conflicts = rules_for(gem_bid_document_lines(BID))
    assert conflicts == []
    expect = {
        "emd_required": True,
        "emd_amount": 50000,
        "epbg_required": True,
        "epbg_percentage": 5,
        "epbg_duration_months": 14,
        "mse_relaxation": "complete",
        "startup_relaxation": "none",
        "min_turnover_lakh": 25,
        "experience_years": 3,
        "past_performance_percent": 30,
        "total_quantity": 2,
        "item_category": "Reverse Osmosis Plant (Q2)",
        "ministry": "Ministry Of Jal Shakti",
        "department": "Department Of Water Resources",
        "organisation": "Central Water Commission",
        "bid_validity_days": 90,
        "evaluation_method": "Total value wise evaluation",
        "bid_end": "22-12-2026 15:00:00",
        "bid_opening": "22-12-2026 15:30:00",
    }
    for key, value in expect.items():
        assert rules[key]["status"] == "found", key
        assert rules[key]["normalized"] == value, key
        assert rules[key]["evidence_ids"], key
    assert rules["emd_amount"]["unit"] == "INR"
    assert "Experience Criteria" in rules["documents_required"]["value"]
    assert rules["oem_turnover_lakh"]["status"] == "absent"
    assert rules["oem_turnover_lakh"]["value"] is None and rules["oem_turnover_lakh"]["evidence_ids"] == []
    assert rules["delivery_days"]["status"] == "absent"


def test_emd_and_epbg_required_are_section_scoped() -> None:
    rules, _ = rules_for(gem_bid_document_lines(BID, emd_required=False, epbg_required=True, emd_amount="0"))
    assert rules["emd_required"]["normalized"] is False
    assert rules["epbg_required"]["normalized"] is True
    rules, _ = rules_for(gem_bid_document_lines(BID, emd_required=True, epbg_required=False))
    assert rules["emd_required"]["normalized"] is True
    assert rules["epbg_required"]["normalized"] is False


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Yes | Complete", "complete"),
        ("Yes | Partial", "partial"),
        ("Yes", "yes"),
        ("No", "none"),
    ],
)
def test_relaxation_values_preserve_partial(value: str, expected: str) -> None:
    rules, _ = rules_for(gem_bid_document_lines(BID, mse_relaxation=value, startup_relaxation=value))
    assert rules["mse_relaxation"]["normalized"] == expected
    assert rules["startup_relaxation"]["normalized"] == expected
    assert rules["mse_relaxation"]["value"] == value


def test_separate_relaxation_variants() -> None:
    rules, _ = rules_for(
        [
            "MSE Relaxation for Years Of Experience",
            "Yes | Partial",
            "MSE Relaxation for Turnover",
            "No",
            "Startup Relaxation for Years Of Experience",
            "No",
            "Startup Relaxation for Turnover",
            "Yes | Complete",
        ]
    )
    assert rules["mse_relaxation_experience"]["normalized"] == "partial"
    assert rules["mse_relaxation_turnover"]["normalized"] == "none"
    assert rules["startup_relaxation_experience"]["normalized"] == "none"
    assert rules["startup_relaxation_turnover"]["normalized"] == "complete"
    assert rules["mse_relaxation"]["status"] == "absent"


def test_flattened_label_and_value_on_one_line() -> None:
    rules, _ = rules_for(
        [
            "ईएमडी राशि/EMD Amount: 1,25,000",
            "ePBG Percentage(%) 3.00",
            "Minimum Average Annual Turnover of the bidder (For 3 Years) 1.5 Crore",
            "OEM Average Turnover (Last 3 Years) 500 Lakh (s)",
            "Delivery Period (in days) 45",
        ]
    )
    assert rules["emd_amount"]["normalized"] == 125000
    assert rules["epbg_percentage"]["normalized"] == 3
    assert rules["min_turnover_lakh"]["normalized"] == 150
    assert rules["oem_turnover_lakh"]["normalized"] == 500
    assert rules["delivery_days"]["normalized"] == 45


def test_label_wrapped_across_lines_and_footer_tokens() -> None:
    rules, _ = rules_for(
        [
            "बिडर का न्यूनतम औसत वार्षिक टर्नओवर (3 वर्षों का)/Minimum Average Annual",
            "Turnover of the bidder (For 3 Years)",
            "3 / 8",
            "40 Lakh (s)",
            "Years of Past Experience Required for same/similar product 2 / 8",
            "5 Year (s)",
        ]
    )
    assert rules["min_turnover_lakh"]["normalized"] == 40
    assert len(rules["min_turnover_lakh"]["evidence_ids"]) == 3
    assert rules["experience_years"]["normalized"] == 5


def test_absent_labels_never_guess() -> None:
    rules, _ = rules_for(["Supply of RO plant 500 LPH", "EMD will be as per norms", "Quantity 2"])
    assert rules["emd_amount"]["status"] == "absent"
    assert rules["emd_required"]["status"] == "absent"
    assert rules["total_quantity"]["status"] == "absent"
    # A label followed directly by another label has no value.
    rules, _ = rules_for(["EMD Amount", "ePBG Percentage(%)", "5"])
    assert rules["emd_amount"]["status"] == "absent"
    assert rules["epbg_percentage"]["normalized"] == 5


def test_option_clause_is_not_a_delivery_period() -> None:
    rules, conflicts = rules_for(
        [
            "Delivery Period (in days) 45",
            "minimum of 30 days. If the original delivery period is less than 30 days, the additional time equals the",
            "delivery period while exercising the option clause. Bidders must comply with these terms.",
            "2. Buyer Added Bid Specific ATC",
        ]
    )
    assert rules["delivery_days"]["status"] == "found"
    assert rules["delivery_days"]["normalized"] == 45
    assert conflicts == []
    rules, _ = rules_for(
        [
            "If the original delivery period is less than 30 days, the additional time equals the",
            "delivery period while exercising the option clause.",
            "2. Scope of Supply",
        ]
    )
    assert rules["delivery_days"]["status"] == "absent"


def test_percentage_of_total_quantity_is_not_a_second_quantity() -> None:
    rules, conflicts = rules_for(
        [
            "कुल मात्रा/Total Quantity 2",
            "opportunity to match L-1 price and contract will be awarded for 25% (selected by Buyer) percentage of total",
            "quantity. The buyers are advised to refer the OM_No.1_4_2021_PPD_dated_18.05.2023 for compliance of",
        ]
    )
    assert rules["total_quantity"]["status"] == "found"
    assert rules["total_quantity"]["normalized"] == 2
    assert all(conflict["field"] != "total_quantity" for conflict in conflicts)


def test_conflicting_labelled_values() -> None:
    rules, conflicts = rules_for(["Total Quantity", "2", "Some text", "Total Quantity", "4"])
    assert rules["total_quantity"]["status"] == "conflict"
    assert rules["total_quantity"]["normalized"] is None
    assert conflicts == [
        {
            "field": "total_quantity",
            "values": ["2", "4"],
            "evidence_ids": rules["total_quantity"]["evidence_ids"],
        }
    ]


def test_table_date_in_right_column_before_wrapped_opening_label() -> None:
    rules, _ = rules_for(
        [
            "बिड बंद होने की तारीख/समय /Bid End Date/Time 14-12-2026 20:00:00",
            "बिड खुलने की तारीख/समय /Bid Opening 15-12-2026 20:00:00",
            "Date/Time",
            "Bid Opening will follow the procurement rules.",
        ]
    )
    assert rules["bid_end"]["value"] == "14-12-2026 20:00:00"
    assert rules["bid_opening"]["value"] == "15-12-2026 20:00:00"
    assert rules["bid_opening"]["evidence_ids"] == ["E2"]


@pytest.mark.parametrize(
    ("value", "normalized"), [("No", "none"), ("Yes | Complete", "complete"), ("Yes | Partial", "partial")]
)
def test_wrapped_relaxation_keeps_right_cell_and_both_source_lines(value: str, normalized: str) -> None:
    fields, conflicts = rules_for(
        [
            f"छूट /MSE Relaxation for Years of {value}",
            "Experience and Turnover",
            f"Startup Relaxation for Years Of Experience {value}",
            "and Turnover",
            "Document required from seller",
        ]
    )
    assert not conflicts
    assert fields["mse_relaxation"]["normalized"] == normalized
    assert fields["mse_relaxation"]["evidence_ids"] == ["E1", "E2"]
    assert fields["startup_relaxation"]["normalized"] == normalized
    assert fields["startup_relaxation"]["evidence_ids"] == ["E3", "E4"]
    assert fields["startup_relaxation_experience"]["status"] == "absent"


@pytest.mark.parametrize(("group", "key"), [("MSE", "mse"), ("Startup", "startup")])
@pytest.mark.parametrize(
    ("answer", "expected"), [("Yes | Complete", "complete"), ("Yes | Partial", "partial"), ("No", "none")]
)
def test_relaxation_answer_before_final_turnover_line(
    group: str, key: str, answer: str, expected: str
) -> None:
    for prefix in (
        [f"छूट / {group}", "Relaxation for Years Of Experience and"],
        [f"{group} Relaxation for Years Of Experience and"],
    ):
        lines = [*prefix[:-1], f"{prefix[-1]} {answer}", "Turnover"]
        fields, conflicts = rules_for([*lines, "EMD Detail", "Required No"])
        assert not conflicts
        field = fields[key + "_relaxation"]
        assert field["normalized"] == expected
        assert field["value"] == answer
        assert field["evidence_ids"] == [f"E{i + 1}" for i in range(len(lines))]
        assert fields[key + "_relaxation_experience"]["status"] == "absent"
        assert fields[key + "_relaxation_turnover"]["status"] == "absent"
        assert fields["emd_required"]["normalized"] is False


def test_interrupted_relaxation_does_not_guess_scope_or_borrow_the_next_row() -> None:
    fields, _ = rules_for(
        [
            "छूट / MSE",
            "Relaxation for Years of Experience and Yes | Complete",
            "Turnover of the bidder 10 Lakh",
            "Startup Relaxation for Years of Experience Yes | Partial",
            "Turnover",
            "Startup Relaxation for Turnover No",
        ]
    )
    assert fields["mse_relaxation"]["status"] == fields["mse_relaxation_experience"]["status"] == "absent"
    assert fields["startup_relaxation_experience"]["normalized"] == "partial"
    assert fields["startup_relaxation_turnover"]["normalized"] == "none"
    assert fields["startup_relaxation"]["status"] == "absent"


def test_cached_truncated_scope_cannot_grant_an_experience_waiver() -> None:
    from app.jobs.detail import with_listing_checks

    fields, _ = rules_for(
        ["Startup Relaxation for Years of Experience Yes | Complete", "Delivery Period 90 days"]
    )
    bad = {**fields["startup_relaxation_experience"], "value": "and Yes | Complete"}
    cached = {"rules": [bad, fields["delivery_days"]]}
    result = with_listing_checks(cached, None)
    assert result["rules"][0]["status"] == "absent"
    assert result["rules"][0]["normalized"] is None
    assert result["rules"][1]["normalized"] == 90
    assert cached["rules"][0]["status"] == "found"


def test_relaxation_must_not_cross_a_page_or_an_intervening_cell() -> None:
    label = "MSE Relaxation for Years of Experience and Yes | Complete"
    for gap in ([], [SourceLine(text="Other conditions", page=1)]):
        doc = SourceDocument(
            "f0",
            "main",
            0,
            "https://bidplus.gem.gov.in/showbidDocument/1",
            None,
            "pdf",
            "extracted",
            [SourceLine(text=label, page=1), *gap, SourceLine(text="Turnover", page=1 if gap else 2)],
        )
        fields, _ = extract_rules(build_evidence([doc]).for_source(0))
        assert all(r["status"] == "absent" for r in fields if r["key"].startswith("mse_relaxation"))


def test_emd_amount_cannot_borrow_no_from_epbg_section() -> None:
    rules, conflicts = rules_for(
        [
            "ईएमडी /EMD Detail",
            "Advisory Bank ICICI",
            "राशि /EMD Amount 12522",
            "ePBG Detail",
            "आवश्यकता/Required No",
            "Estimated Bid Value indicated above is for guidance on EMD amount and",
            "2. Other terms",
        ]
    )
    assert not conflicts
    assert rules["emd_required"]["status"] == "absent"
    assert rules["emd_amount"]["normalized"] == 12522
    assert rules["epbg_required"]["normalized"] is False


def test_numeric_cells_between_lines_of_a_bilingual_label() -> None:
    rules, conflicts = rules_for(
        [
            "टनओवर/Minimum Average Annual 6.49 Lakh (s)",
            "Turnover of the bidder (For the last 3",
            "Financial Years)",
            "52 Lakh (s)",
            "का)/OEM Average Turnover (Last 3 Years)",
            "उत्पाद 78 अपेक्षित",
            "ईपीबीजी /Duration of ePBG 18",
            "required (Months).",
        ]
    )
    assert not conflicts
    assert rules["min_turnover_lakh"]["normalized"] == 6.49
    assert rules["min_turnover_lakh"]["evidence_ids"] == ["E1", "E2"]
    assert rules["oem_turnover_lakh"]["normalized"] == 52
    assert rules["oem_turnover_lakh"]["evidence_ids"] == ["E4", "E5"]
    assert rules["epbg_duration_months"]["normalized"] == 18
    assert rules["epbg_duration_months"]["evidence_ids"] == ["E7", "E8"]


def test_scoped_relaxation_and_narrative_reference() -> None:
    rules, conflicts = rules_for(
        [
            "छूट / MSE Yes | Complete",
            "Relaxation for Years Of Experience",
            "छूट / Startup Yes | Partial",
            "Relaxation for Turnover",
            "पद्धति/Evaluation Method Total value wise evaluation",
            "For a different class, the bid evaluation method of either Total Value-wise or Item-",
            "wise may be used.",
        ]
    )
    assert not conflicts
    assert rules["mse_relaxation_experience"]["normalized"] == "complete"
    assert rules["startup_relaxation_turnover"]["normalized"] == "partial"
    assert rules["mse_relaxation"]["status"] == rules["startup_relaxation"]["status"] == "absent"
    assert rules["evaluation_method"]["value"] == "Total value wise evaluation"


def test_overflowing_number_cell_does_not_crash_reader() -> None:
    rules, _ = rules_for(["EMD Amount " + "9" * 400])
    assert rules["emd_amount"]["status"] == "absent"


def test_schedule_deposits_keep_their_own_amounts_and_sources() -> None:
    rules, conflicts = rules_for(
        [
            "Evaluation Method Group wise evaluation",
            "EMD Detail",
            "Schedule 1 water system /EMD 121300",
            "Amount (In INR)",
            "Schedule 2 /EMD Amount (In INR) 143550",
            "ePBG Detail",
            "Required No",
            "Evaluation Method ( Group Wise Evaluation Method )",
            "Contract will be awarded by schedule.",
        ]
    )
    assert not conflicts
    assert rules["emd_amount"]["status"] == rules["emd_required"]["status"] == "absent"
    assert rules["emd_schedule_1"]["normalized"] == 121300
    assert rules["emd_schedule_1"]["evidence_ids"] == ["E3", "E4"]
    assert rules["emd_schedule_2"]["normalized"] == 143550
    assert rules["emd_schedule_2"]["evidence_ids"] == ["E5"]
    assert rules["epbg_required"]["normalized"] is False
    assert rules["evaluation_method"]["value"] == "Group wise evaluation"


def test_two_amounts_for_the_same_schedule_do_conflict() -> None:
    fields, conflicts = rules_for(
        [
            "EMD Detail",
            "Schedule 3 /EMD Amount (In INR) 60000",
            "Schedule 3 /EMD Amount (In INR) 52500",
        ]
    )
    assert fields["emd_schedule_3"]["normalized"] is None
    assert conflicts == [
        {"field": "emd_schedule_3", "values": ["60000", "52500"], "evidence_ids": ["E2", "E3"]}
    ]


def test_delivery_advisory_cannot_borrow_a_number_from_the_next_field() -> None:
    from app.jobs.detail import with_listing_checks

    rules, _ = rules_for(
        [
            "Please refer to the attached BOQ for the consignee list and delivery period.",
            "0RCM / Input Tax Credit (ITC) and Reverse Charge Details",
        ]
    )
    assert rules["delivery_days"]["status"] == "absent"
    for value in ("0 days", "0RCM / Tax", "2. Terms and conditions", "12 weeks"):
        rules, _ = rules_for(["Delivery Period", value])
        assert rules["delivery_days"]["status"] == "absent"
    for value in ("90", "90 working days", "Supply of 3 items within 90 days from contract"):
        rules, _ = rules_for(["Delivery Period", value])
        assert rules["delivery_days"]["normalized"] == 90
    cached = {"rules": [{**rules["delivery_days"], "value": "0RCM / Tax", "normalized": 0}]}
    clean = with_listing_checks(cached, None)
    assert clean["rules"][0]["status"] == "absent"
    assert not clean["rules"][0]["evidence_ids"]
    assert cached["rules"][0]["status"] == "found"
