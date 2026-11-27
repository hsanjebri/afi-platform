"""Reciprocal rank fusion of ranked candidate lists. Pure: standard library only."""
from collections.abc import Sequence

Key = tuple[str, int]  # (document id, chunk index)


def rrf(ranked_lists: Sequence[Sequence[Key]], k_const: int = 60) -> list[tuple[Key, float]]:
    scores: dict[Key, float] = {}
    for ranked in ranked_lists:
        seen: set[Key] = set()
        for rank, key in enumerate(ranked, start=1):
            if key in seen:
                continue
            seen.add(key)
            scores[key] = scores.get(key, 0.0) + 1.0 / (k_const + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
