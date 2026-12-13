"""Weighted reciprocal-rank fusion."""

from __future__ import annotations

LEXICAL_WEIGHT = 0.45
VECTOR_WEIGHT = 0.55
RRF_K = 60


def fuse(lexical: list[str], vector: list[str]) -> list[tuple[str, float]]:
    """score = 0.45 / (60 + lexical_rank) + 0.55 / (60 + vector_rank). Ranks are one-based.

    A missing rank contributes zero. Ties break by lexical rank, then vector rank,
    then bid number, so ordering is deterministic.
    """
    lex_rank = {bid: i + 1 for i, bid in enumerate(lexical)}
    vec_rank = {bid: i + 1 for i, bid in enumerate(vector)}
    scores: dict[str, float] = {}
    for bid in lex_rank.keys() | vec_rank.keys():
        score = 0.0
        if bid in lex_rank:
            score += LEXICAL_WEIGHT / (RRF_K + lex_rank[bid])
        if bid in vec_rank:
            score += VECTOR_WEIGHT / (RRF_K + vec_rank[bid])
        scores[bid] = score
    big = 10**9
    return sorted(
        scores.items(),
        key=lambda kv: (-kv[1], lex_rank.get(kv[0], big), vec_rank.get(kv[0], big), kv[0]),
    )


def max_fused_score() -> float:
    return LEXICAL_WEIGHT / (RRF_K + 1) + VECTOR_WEIGHT / (RRF_K + 1)
