"""Deterministic numbered evidence shared by rules, BoQ parsing, the model and validation.

Every line from every readable source gets one global integer ID in source
order (main PDF first, then attachments by position). The model sees a
budgeted subset rendered as ``[id] text``; claims may only cite IDs that were
actually supplied.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.documents.model import SourceDocument

MAX_SOURCE_CHARS = 40_000
MAX_TOTAL_CHARS = 96_000
MAIN_HEADER_LINES = 80

_FOOTER = re.compile(r"^\s*(?:page\s*)?\d{1,4}\s*(?:/|of)\s*\d{1,4}\s*$", re.IGNORECASE)
_INLINE_FOOTER = re.compile(r"\s+\d{1,4}\s*/\s*\d{1,4}\s*$")

# Exact standard GeM boilerplate that never carries buyer-specific terms. Product
# specifications, conditional wording and buyer-added terms are never dropped.
_BOILERPLATE = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"^this bid is (?:also )?governed by the general terms and conditions",
        r"^disclaimer\s*/?\s*(?:अस्वीकरण)?\s*$",
        r"^---\s*thank you\s*---$",
        r"^\*?\s*this document is (?:digitally|electronically) generated",
        r"^the following general terms and conditions shall apply",
        r"^गवर्नमेंट ई मार्केटप्लेस\s*$",
        r"^government e marketplace\s*$",
    )
]


def is_footer(text: str) -> bool:
    return bool(_FOOTER.match(text))


def strip_footer(text: str) -> str:
    """Remove trailing page tokens such as ``2 / 8`` that PDF flattening glues onto a line."""
    if is_footer(text):
        return ""
    return _INLINE_FOOTER.sub("", text) if len(text) > 12 else text


def is_boilerplate(text: str) -> bool:
    return any(p.search(text.strip()) for p in _BOILERPLATE)


@dataclass(frozen=True)
class EvidenceLine:
    line_no: int
    source_index: int
    file_id: str
    role: str
    file_name: str | None
    file_type: str | None
    source_url: str
    page: int | None
    row: int | None
    sheet: str | None
    cell: str | None
    text: str
    ocr: bool

    @property
    def evidence_id(self) -> str:
        return f"E{self.line_no}"

    def reference(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "file_id": self.file_id,
            "file_name": self.file_name,
            "file_type": self.file_type,
            "source_url": self.source_url,
            "page": self.page,
            "row": self.row,
            "sheet": self.sheet,
            "cell": self.cell,
            "line_no": self.line_no,
            "text": self.text,
            "ocr": self.ocr,
        }


@dataclass
class EvidenceSet:
    lines: list[EvidenceLine]
    sources: list[SourceDocument]
    by_id: dict[int, EvidenceLine] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.by_id = {line.line_no: line for line in self.lines}

    def for_source(self, index: int) -> list[EvidenceLine]:
        return [line for line in self.lines if line.source_index == index]

    def references(self, ids: set[str]) -> list[dict[str, Any]]:
        return [line.reference() for line in self.lines if line.evidence_id in ids]


def build_evidence(sources: list[SourceDocument]) -> EvidenceSet:
    lines: list[EvidenceLine] = []
    n = 0
    for index, source in enumerate(sources):
        for raw in source.lines:
            text = strip_footer(raw.text).strip()
            if not text or is_boilerplate(text):
                continue
            n += 1
            lines.append(
                EvidenceLine(
                    line_no=n,
                    source_index=index,
                    file_id=source.file_id,
                    role=source.role,
                    file_name=source.file_name,
                    file_type=source.file_type,
                    source_url=source.source_url,
                    page=raw.page,
                    row=raw.row,
                    sheet=raw.sheet,
                    cell=raw.cell,
                    text=text,
                    ocr=raw.ocr,
                )
            )
    return EvidenceSet(lines=lines, sources=sources)


@dataclass
class ModelInput:
    text: str
    supplied_ids: set[int]
    truncated: bool
    chars: int


def _label(index: int, source: SourceDocument) -> str:
    kind = "Main bid document" if source.role == "main" else f"Attachment {source.position}"
    name = f' "{source.file_name[:160]}"' if source.file_name else ""
    return f"=== Source S{index + 1}: {kind}{name} ({source.file_type or 'unknown'}) ==="


def _cost(line: EvidenceLine) -> int:
    return len(line.text) + len(str(line.line_no)) + 4


# Long BOQs often precede the buyer's extra conditions on the last pages.
# Keep a condition and the following value together even if the middle is cut.
_CONDITION = re.compile(
    r"\b(?:buyer\s+added|additional\s+(?:terms|conditions)|rejection|reject(?:ed)?|"
    r"ineligible|disqualifi\w*|mandatory|shall\s+(?:not|only)|must\s+(?:not|have)|"
    r"warranty|turnover|past\s+performance|experience\s+criteria|installation|"
    r"delivery\s+period|bid\s+security|EMD|ePBG|OEM\s+authori[sz]ation)\b"
    r"|अनिवार्य|अस्वीकृत|पात्रता|अतिरिक्त शर्त",
    re.IGNORECASE,
)


def _priority_order(lines: list[EvidenceLine], header: int) -> list[EvidenceLine]:
    priority = dict.fromkeys(range(min(len(lines), header)))
    for index in range(header, len(lines)):
        if _CONDITION.search(lines[index].text):
            priority[index] = None
            if index + 1 < len(lines):
                priority[index + 1] = None
    return [lines[i] for i in priority] + [line for i, line in enumerate(lines) if i not in priority]


def budget_evidence(
    evidence: EvidenceSet,
    *,
    max_source_chars: int = MAX_SOURCE_CHARS,
    max_total_chars: int = MAX_TOTAL_CHARS,
    header_lines: int = MAIN_HEADER_LINES,
) -> ModelInput:
    """Prioritise the main header and buyer conditions, then share space across sources."""
    per_source = [evidence.for_source(i) for i in range(len(evidence.sources))]
    labels = [_label(i, s) for i, s in enumerate(evidence.sources)]
    total = 0
    used = [0] * len(per_source)
    chosen: set[int] = set()
    # Reserve source labels first. Even extreme file counts must respect the prompt limit.
    for i, label in enumerate(labels):
        if total + len(label) + 1 > max_total_chars:
            labels = labels[:i]
            break
        total += len(label) + 1

    def take(i: int, line: EvidenceLine) -> bool:
        nonlocal total
        cost = _cost(line)
        if used[i] + cost > max_source_chars or total + cost > max_total_chars:
            return False
        chosen.add(line.line_no)
        used[i] += cost
        total += cost
        return True

    active = {}
    for i in range(len(labels)):
        lines = per_source[i]
        if i == 0:
            for line in lines[:header_lines]:
                take(i, line)
            lines = lines[header_lines:]
        active[i] = iter(_priority_order(lines, 4 if i else 0))
    while active:
        for i in list(active):
            for line in active[i]:
                # Skip an oversized row without losing all the following rows.
                if take(i, line):
                    break
            else:
                del active[i]

    blocks: list[str] = []
    for i, label in enumerate(labels):
        blocks.append(label)
        blocks.extend(f"[{line.line_no}] {line.text}" for line in per_source[i] if line.line_no in chosen)
    truncated = len(chosen) < len(evidence.lines)
    return ModelInput(text="\n".join(blocks), supplied_ids=chosen, truncated=truncated, chars=total)
