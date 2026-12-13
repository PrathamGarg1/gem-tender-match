"""Query and index text normalization."""

from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"\s+")
_TOKEN = re.compile(r"[0-9A-Za-z\u0900-\u097F]+")


def normalize_text(value: str) -> str:
    """Unicode-normalize and collapse whitespace while keeping case and acronyms."""
    return _WS.sub(" ", unicodedata.normalize("NFKC", value)).strip()


def index_input(title: str, category: str | None) -> str:
    return f"{normalize_text(title)} | {normalize_text(category or '')}"


def query_tokens(query: str) -> list[str]:
    """Tokens for FTS. Short tokens (RO, AC, UPS) are kept, never dropped as stopwords."""
    seen: list[str] = []
    for token in _TOKEN.findall(normalize_text(query)):
        lowered = token.lower()
        if lowered not in seen:
            seen.append(lowered)
    return seen[:32]


def fts_match_expression(query: str) -> str | None:
    """Build an FTS5 MATCH expression.

    Terms of three characters or fewer use whole-token matching so RO does not
    match inside longer words. Longer terms also allow prefix matches
    (filter -> filters). Every term is quoted so user input cannot inject FTS syntax.
    """
    parts: list[str] = []
    for token in query_tokens(query):
        if len(token) <= 3:
            parts.append(f'"{token}"')
        else:
            parts.append(f'"{token}"*')
    if not parts:
        return None
    return " OR ".join(parts)
