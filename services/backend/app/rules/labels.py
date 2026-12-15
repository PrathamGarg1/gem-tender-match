"""Label-aware rules over the main GeM bid document.

Values are taken only from the text next to a known English label (bilingual
Hindi prefixes are ignored). A missing label yields ``absent`` with a null
value; rules never guess and the model never overwrites them. Partial
relaxations stay partial.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from app.ai.evidence import EvidenceLine

Normalized = str | int | float | bool | None
Parser = Callable[[str], tuple[Normalized, str | None]]

LOOKAHEAD_LINES = 3
SECTION_WINDOW = 12


def _num(text: str) -> float | None:
    match = re.search(r"(\d[\d,]*(?:\.\d+)?)", text)
    if not match:
        return None
    try:
        value = float(match.group(1).replace(",", ""))
        return value if math.isfinite(value) else None
    except ValueError:
        return None


def _int_or_float(value: float) -> int | float:
    return int(value) if value.is_integer() else value


def parse_yes_no(text: str) -> tuple[Normalized, str | None]:
    t = text.strip().lower()
    if re.match(r"^(yes|हाँ|हां)\b", t):
        return True, None
    if re.match(r"^(no|नहीं)\b", t):
        return False, None
    return None, None


def parse_rupees(text: str) -> tuple[Normalized, str | None]:
    value = _num(text)
    return (round(value) if value is not None else None), "INR"


def parse_percent(text: str) -> tuple[Normalized, str | None]:
    value = _num(text)
    return (_int_or_float(value) if value is not None else None), "%"


def parse_months(text: str) -> tuple[Normalized, str | None]:
    value = _num(text)
    return (_int_or_float(value) if value is not None else None), "months"


def parse_years(text: str) -> tuple[Normalized, str | None]:
    value = _num(text)
    return (_int_or_float(value) if value is not None else None), "years"


def parse_days(text: str) -> tuple[Normalized, str | None]:
    value = _num(text)
    return (_int_or_float(value) if value is not None else None), "days"


def parse_delivery_days(text: str) -> tuple[Normalized, str | None]:
    """Accept a day count or a numeric field, never a number embedded in unrelated text."""
    value = text.strip(" :|-")
    match = re.search(
        r"(?<![\w.,])(\d+(?:\.\d+)?)\s*(?:(?:calendar|working|business)\s+)?days?\b", value, re.I
    )
    if not match:
        match = re.fullmatch(r"(\d+(?:\.\d+)?)\.?", value)
    if not match:
        return None, None
    days = _num(match[1])
    return (_int_or_float(days), "days") if days is not None and days > 0 else (None, None)


def parse_quantity(text: str) -> tuple[Normalized, str | None]:
    value = _num(text)
    return (_int_or_float(value) if value is not None else None), None


def parse_lakh(text: str) -> tuple[Normalized, str | None]:
    """Turnover in whole lakh: '25 Lakh (s)' -> 25, '1.5 Crore' -> 150, '5000000' rupees -> 50."""
    value = _num(text)
    if value is None:
        return None, "lakh"
    t = text.lower()
    if "crore" in t or re.search(r"\bcr\b", t):
        value *= 100
    elif "lakh" not in t and "lac" not in t and value >= 100_000:
        value /= 100_000
    return (_int_or_float(round(value, 2)) if math.isfinite(value) else None), "lakh"


def parse_relaxation(text: str) -> tuple[Normalized, str | None]:
    """'Yes | Complete' -> complete, 'Yes | Partial' -> partial, 'No' -> none, bare 'Yes' -> yes."""
    t = text.lower()
    if re.match(r"^\s*(no|नहीं)\b", t):
        return "none", None
    if "partial" in t or "आंशिक" in t:
        return "partial", None
    if "complete" in t or "full" in t or "पूर्ण" in t:
        return "complete", None
    if re.match(r"^\s*(yes|हाँ|हां)\b", t):
        return "yes", None
    return None, None


def parse_text(text: str) -> tuple[Normalized, str | None]:
    return text.strip() or None, None


@dataclass(frozen=True)
class Rule:
    key: str
    label: str
    pattern: re.Pattern[str]
    parser: Parser
    section: re.Pattern[str] | None = None
    multiline: bool = False


def _p(text: str) -> re.Pattern[str]:
    return re.compile(text, re.IGNORECASE)


_EMD_SECTION = _p(r"\bEMD\s+Detail\b")
_EPBG_SECTION = _p(r"\bePBG\s+Detail\b")
_SECTION_START = _p(r"\b(?:EMD|ePBG|Bid)\s+Details?\b")
_REQUIRED = _p(r"(?:^|/|\s)Required\b(?!\s+from)")
# An unfinished "and" may join the turnover condition on another line.
# It is never an experience-only label.
_NOT_AND_TURNOVER = r"(?!\s+and\b)"

RULES: list[Rule] = [
    Rule("emd_required", "EMD required", _REQUIRED, parse_yes_no, section=_EMD_SECTION),
    Rule("emd_amount", "EMD amount", _p(r"\bEMD\s+Amount\b"), parse_rupees),
    Rule("epbg_required", "ePBG required", _REQUIRED, parse_yes_no, section=_EPBG_SECTION),
    Rule("epbg_percentage", "ePBG percentage", _p(r"\bePBG\s+Percentage\s*\(\s*%\s*\)"), parse_percent),
    Rule("epbg_duration_months", "ePBG duration", _p(r"\bDuration\s+of\s+ePBG\s+required"), parse_months),
    Rule(
        "startup_relaxation",
        "Startup relaxation (experience and turnover)",
        _p(r"\bStartup\s+Relaxation\s+for\s+Years\s+Of\s+Experience\s+and\s+Turnover"),
        parse_relaxation,
    ),
    Rule(
        "startup_relaxation_turnover",
        "Startup relaxation for turnover",
        _p(r"\bStartup\s+Relaxation\s+for\s+Turnover"),
        parse_relaxation,
    ),
    Rule(
        "startup_relaxation_experience",
        "Startup relaxation for experience",
        _p(r"\bStartup\s+Relaxation\s+for\s+Years\s+Of\s+Experience\b" + _NOT_AND_TURNOVER),
        parse_relaxation,
    ),
    Rule(
        "mse_relaxation",
        "MSE relaxation (experience and turnover)",
        _p(r"\bMSE\s+Relaxation\s+for\s+Years\s+Of\s+Experience\s+and\s+Turnover"),
        parse_relaxation,
    ),
    Rule(
        "mse_relaxation_turnover",
        "MSE relaxation for turnover",
        _p(r"\bMSE\s+Relaxation\s+for\s+Turnover"),
        parse_relaxation,
    ),
    Rule(
        "mse_relaxation_experience",
        "MSE relaxation for experience",
        _p(r"\bMSE\s+Relaxation\s+for\s+Years\s+Of\s+Experience\b" + _NOT_AND_TURNOVER),
        parse_relaxation,
    ),
    Rule(
        "min_turnover_lakh",
        "Minimum average annual turnover of the bidder",
        _p(r"\bMinimum\s+Average\s+Annual\s+Turnover\s+of\s+the\s+bidder"),
        parse_lakh,
    ),
    Rule(
        "oem_turnover_lakh",
        "OEM average turnover",
        _p(r"\bOEM\s+Average\s+(?:Annual\s+)?Turnover"),
        parse_lakh,
    ),
    Rule(
        "experience_years",
        "Years of past experience required",
        _p(r"\bYears\s+of\s+Past\s+Experience\s+Required"),
        parse_years,
    ),
    Rule("past_performance_percent", "Past performance", _p(r"^\s*Past\s+Performance\b"), parse_percent),
    Rule("total_quantity", "Total quantity", _p(r"\bTotal\s+Quantity\b"), parse_quantity),
    Rule("item_category", "Item category", _p(r"\bItem\s+Category\b"), parse_text, multiline=True),
    Rule("ministry", "Ministry/State", _p(r"\bMinistry\s*/\s*State\s+Name\b"), parse_text),
    Rule("department", "Department", _p(r"\bDepartment\s+Name\b"), parse_text),
    Rule("organisation", "Organisation", _p(r"\bOrgani[sz]ation\s+Name\b"), parse_text),
    Rule(
        "documents_required",
        "Documents required from seller",
        _p(r"\bDocument\s+required\s+from\s+seller\b"),
        parse_text,
        multiline=True,
    ),
    # On two-column PDFs the date can sit beside "Bid Opening", with the
    # remainder of the label on the next line. Only accept that form before a date.
    Rule(
        "bid_end",
        "Bid end date/time",
        _p(r"\bBid\s+End\s+(?:Date\s*/\s*Time\b|(?=\d{1,2}[-/]\d{1,2}[-/]\d{4}))"),
        parse_text,
    ),
    Rule(
        "bid_opening",
        "Bid opening date/time",
        _p(r"\bBid\s+Opening\s+(?:Date\s*/\s*Time\b|(?=\d{1,2}[-/]\d{1,2}[-/]\d{4}))"),
        parse_text,
    ),
    Rule("bid_validity_days", "Bid offer validity", _p(r"\bBid\s+Offer\s+Validity\b"), parse_days),
    Rule(
        "delivery_days",
        "Delivery period",
        _p(r"\bDelivery\s+(?:Period|Days|Time)\b(?:\s*\(\s*(?:in\s+)?days\s*\))?"),
        parse_delivery_days,
    ),
    Rule("evaluation_method", "Evaluation method", _p(r"\bEvaluation\s+Method\b"), parse_text),
]

# Any known label; used to stop value lookahead at the next field.
_ANY_LABEL = re.compile(
    "|".join(r.pattern.pattern for r in RULES)
    + r"|\bAdvisory\s+Bank\b|\bEMD\s+Detail\b|\bePBG\s+Detail\b|\bBid\s+Details\b|\bBid\s+Number\b"
    + r"|\bDated\b|\bBid\s+to\s+RA\b|\bType\s+of\s+Bid\b|\bConsignee",
    re.IGNORECASE,
)
_TRAILING_QUALIFIER = re.compile(r"^\s*(?:\([^)]{0,40}\))?\s*[:.\-–]*\s*")
# GeM's standard option clause mentions "delivery period" and "30 days" but is not the
# labelled delivery period. "percentage of total / quantity" is the L1 split clause, not
# the Total Quantity field.
_OPTION_CLAUSE = re.compile(
    r"option clause|additional time equals|original delivery period|exercising the option",
    re.IGNORECASE,
)
_OF_TOTAL = re.compile(r"\bof\s+$", re.IGNORECASE)


def _remainder(text: str, end: int) -> str:
    rest = text[end:]
    rest = _TRAILING_QUALIFIER.sub("", rest, count=1)
    return rest.strip(" :|-")


@dataclass
class Match:
    value: str
    normalized: Normalized
    unit: str | None
    evidence_ids: list[str]
    schedule: str | None = None


# In the two-column GeM form, the right-column answer can precede the
# continuation of the left-column label in native PDF reading order.
_RELAXATION_ROW = _p(
    r"\b((?:MSE|Startup)(?:\s+Relaxation\s+for\s+Years\s+of(?:\s+Experience)?)?)"
    r"\s+(Yes\b.*|No\b.*|हाँ.*|नहीं.*)$"
)
_RELAXATION_CONTINUATION = _p(
    r"^(?:Relaxation\s+for\s+(?:Turnover|Years\s+Of\s+Experience(?:\s+and\s+Turnover)?)"
    r"|Experience(?:\s+and\s+Turnover)?|and\s+Turnover)$"
)
_RELAXATION_BEFORE_TURNOVER = _p(
    r"\b((?:MSE|Startup)\s+Relaxation\s+for\s+Years\s+of\s+Experience\s+and)"
    r"\s+(Yes\b.*|No\b.*|हाँ.*|नहीं.*)$"
)
_TURNOVER_CELL = r"(?:₹\s*)?\d[\d,]*(?:\.\d+)?\s*(?:lakhs?|lacs?|crores?|cr\.?)(?:\s*\(s\))?"
_BIDDER_ROW = _p(r"\bMinimum\s+Average\s+Annual\s+(" + _TURNOVER_CELL + r")\s*$")
_BIDDER_CONTINUATION = _p(r"^Turnover\s+of\s+the\s+bidder\b")
_TURNOVER_VALUE = _p(_TURNOVER_CELL)
_EPBG_DURATION = _p(r"\bDuration\s+of\s+ePBG\s+(\d{1,4})\s*$")
_EPBG_MONTHS = _p(r"required\s*\(\s*months?\s*\)\.?")
_SCHEDULE_EMD = _p(
    r"^Schedule\s+(\d{1,4})\b.*?\bEMD\s+(?:(Amount)\s*(?:\(in\s+INR\))?\s*)?"
    r"₹?\s*(\d[\d,]*(?:\.\d+)?)\s*$"
)
_EMD_AMOUNT_SUFFIX = _p(r"Amount\s*\(in\s+INR\)\.?")
_EVALUATION_HEADING = _p(r"^\s*\([^)]*\bEvaluation\s+Method\s*\)\.?\s*$")


def _turnover_row(rule: Rule, first: EvidenceLine, second: EvidenceLine) -> Match | None:
    """A GeM turnover amount may precede the end of the left-hand label."""
    if first.page != second.page:
        return None
    if rule.key == "min_turnover_lakh":
        row = _BIDDER_ROW.search(first.text)
        if not row or not _BIDDER_CONTINUATION.match(second.text.strip()):
            return None
        value = row[1]
    else:
        # Only associate an isolated amount with an otherwise empty OEM row.
        label = rule.pattern.search(second.text)
        if not label or _remainder(second.text, label.end()):
            return None
        value = first.text.strip()
        if not _TURNOVER_VALUE.fullmatch(value):
            return None
    normalized, unit = parse_lakh(value)
    if normalized is None:
        return None
    return Match(value, normalized, unit, [first.evidence_id, second.evidence_id])


def _match_at(rule: Rule, lines: list[EvidenceLine], i: int) -> Match | None:
    """Try the label at line i, also allowing it to wrap onto line i+1."""
    text = lines[i].text
    if rule.key == "emd_amount" and (deposit := _SCHEDULE_EMD.match(text)):
        refs = [lines[i].evidence_id]
        if not deposit[2]:
            if (
                i + 1 == len(lines)
                or lines[i].page != lines[i + 1].page
                or not _EMD_AMOUNT_SUFFIX.fullmatch(lines[i + 1].text.strip())
            ):
                return None
            refs.append(lines[i + 1].evidence_id)
        amount, unit = parse_rupees(deposit[3])
        if amount is None:
            return None
        return Match(deposit[3], amount, unit, refs, schedule=deposit[1])
    if rule.key == "epbg_duration_months" and i + 1 < len(lines):
        duration = _EPBG_DURATION.search(text)
        if (
            duration
            and lines[i].page == lines[i + 1].page
            and _EPBG_MONTHS.fullmatch(lines[i + 1].text.strip())
        ):
            return Match(
                duration[1], int(duration[1]), "months", [lines[i].evidence_id, lines[i + 1].evidence_id]
            )
    if rule.parser is parse_lakh and i + 1 < len(lines):
        match = _turnover_row(rule, lines[i], lines[i + 1])
        if match:
            return match
    if rule.parser is parse_relaxation and i + 1 < len(lines):
        # In a narrow table the group can occupy its own line and the answer
        # cell can fall between "Experience and" and the final word "Turnover".
        for end in range(i + 1, min(i + 3, len(lines))):
            if lines[end].page != lines[i].page:
                break
            if lines[end].text.strip().casefold() != "turnover":
                continue
            prefix = " ".join(line.text for line in lines[i:end])
            split = _RELAXATION_BEFORE_TURNOVER.search(prefix)
            if not split or split.start() >= len(text):
                continue
            if end == i + 2 and split.start(2) < len(text):
                continue  # Never skip a row between the answer and the last label word.
            if rule.pattern.fullmatch(f"{split[1]} Turnover") and not _ANY_LABEL.search(split[2]):
                normalized, unit = parse_relaxation(split[2])
                if normalized is not None:
                    refs = [line.evidence_id for line in lines[i : end + 1]]
                    return Match(split[2][:500], normalized, unit, refs)
        row = _RELAXATION_ROW.search(text)
        continuation = lines[i + 1].text.strip()
        if row and _RELAXATION_CONTINUATION.fullmatch(continuation) and lines[i].page == lines[i + 1].page:
            label = f"{row[1]} {continuation}"
            if not rule.pattern.fullmatch(label):
                return None
            normalized, unit = parse_relaxation(row[2])
            if normalized is None:
                return None
            return Match(row[2][:500], normalized, unit, [lines[i].evidence_id, lines[i + 1].evidence_id])
    m = rule.pattern.search(text)
    consumed = i
    searched = text
    found = m
    if m is None and i + 1 < len(lines):
        joined = f"{text} {lines[i + 1].text}"
        m2 = rule.pattern.search(joined)
        if m2 is None or m2.start() >= len(text) or m2.end() <= len(text) + 1:
            return None
        consumed = i + 1
        searched = joined
        found = m2
        rest = _remainder(lines[i + 1].text, m2.end() - len(text) - 1)
    elif m is None:
        return None
    else:
        rest = _remainder(text, m.end())
    if found is None:
        return None
    if rule.key == "delivery_days" and re.search(r"\b(?:refer|see)\b", searched[: found.start()], re.I):
        return None
    if rule.key == "evaluation_method" and _EVALUATION_HEADING.match(searched[found.end() :]):
        return None
    # Narrative paragraphs can mention an evaluation method, amount or
    # turnover and then a numbered clause. They are not table fields.
    if rule.key in ("evaluation_method", "emd_amount", "oem_turnover_lakh", "experience_years"):
        prefix = searched[: found.start()].rstrip()
        if prefix and not prefix.endswith("/"):
            return None
    if rule.key == "total_quantity" and _OF_TOTAL.search(searched[: found.start()]):
        return None

    ids = [lines[k].evidence_id for k in range(i, consumed + 1)]
    value_parts: list[str] = []
    inline_ok = bool(rest) and not _ANY_LABEL.search(rest)
    if inline_ok and rule.parser is not parse_text and rule.parser(rest)[0] is None:
        inline_ok = False
    if inline_ok:
        value_parts.append(rest)
    else:
        for k in range(consumed + 1, min(consumed + 1 + LOOKAHEAD_LINES, len(lines))):
            candidate = lines[k].text.strip()
            if _ANY_LABEL.search(candidate):
                break
            value_parts.append(candidate)
            ids.append(lines[k].evidence_id)
            if not rule.multiline:
                break
    value = " ".join(value_parts).strip()
    if not value:
        return None
    normalized, unit = rule.parser(value)
    if normalized is None and rule.parser is not parse_text:
        return None
    if rule.key == "delivery_days" and _OPTION_CLAUSE.search(f"{searched[found.start() :]} {value}"):
        return None
    return Match(value=value[:500], normalized=normalized, unit=unit, evidence_ids=ids)


def _matches(rule: Rule, lines: list[EvidenceLine]) -> list[Match]:
    found: list[Match] = []
    if rule.section is not None:
        for s, line in enumerate(lines):
            if not rule.section.search(line.text):
                continue
            for i in range(s + 1, min(s + 1 + SECTION_WINDOW, len(lines))):
                if _SECTION_START.search(lines[i].text):
                    break
                match = _match_at(rule, lines, i)
                if match is not None:
                    match.evidence_ids.insert(0, line.evidence_id)
                    found.append(match)
                    break
        return found
    i = 0
    while i < len(lines):
        match = _match_at(rule, lines, i)
        if match is not None:
            found.append(match)
            i += len(match.evidence_ids)
        else:
            i += 1
    return found


def _grouped_rules(lines: list[EvidenceLine]) -> Iterator[tuple[str, str, list[Match]]]:
    """Different lots can have different EMDs. Compare amounts only within one schedule."""
    for rule in RULES:
        matches = _matches(rule, lines)
        if rule.key != "emd_amount":
            yield rule.key, rule.label, matches
            continue
        deposits: dict[str, list[Match]] = {}
        for match in matches:
            if match.schedule is not None:
                deposits.setdefault(match.schedule, []).append(match)
        yield rule.key, rule.label, [m for m in matches if m.schedule is None]
        for schedule, amounts in deposits.items():
            yield f"emd_schedule_{schedule}", f"EMD for schedule {schedule}", amounts


def extract_rules(main_lines: list[EvidenceLine]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (requirements, conflicts) as LabelledRequirement and ConflictWarning dicts."""
    requirements: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for key, label, matches in _grouped_rules(main_lines):
        if not matches:
            requirements.append(
                {
                    "key": key,
                    "label": label,
                    "value": None,
                    "normalized": None,
                    "unit": None,
                    "status": "absent",
                    "evidence_ids": [],
                }
            )
            continue
        distinct = {repr(m.normalized) for m in matches}
        first = matches[0]
        status = "found" if len(distinct) == 1 else "conflict"
        evidence_ids = (
            first.evidence_ids if status == "found" else [e for m in matches for e in m.evidence_ids]
        )
        requirements.append(
            {
                "key": key,
                "label": label,
                "value": first.value,
                "normalized": first.normalized if status == "found" else None,
                "unit": first.unit,
                "status": status,
                "evidence_ids": evidence_ids,
            }
        )
        if status == "conflict":
            conflicts.append(
                {
                    "field": key,
                    "values": list(dict.fromkeys(m.value for m in matches)),
                    "evidence_ids": evidence_ids,
                }
            )
    return requirements, conflicts


RULE_FIELD_WORDS = re.compile(
    r"\b(EMD|earnest money|ePBG|performance (?:bank )?guarantee|PBG|MSE|MSME|start-?up|turnover|"
    r"years? of (?:past )?experience|past experience|ministry)\b",
    re.IGNORECASE,
)
