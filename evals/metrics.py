"""Ranking and classification metrics used by the eval runner. Pure functions, unit-tested."""

from __future__ import annotations

import math
from collections.abc import Sequence


def recall_at_k(ranked: Sequence[str], relevant: dict[str, int], k: int, min_grade: int = 1) -> float:
    rel = {d for d, g in relevant.items() if g >= min_grade}
    if not rel:
        return 0.0
    return len(rel & set(ranked[:k])) / len(rel)


def capped_recall_at_k(ranked: Sequence[str], relevant: dict[str, int], k: int, min_grade: int = 1) -> float:
    """Recall where the denominator is min(|relevant|, k), so a perfect top-k scores 1.0."""
    rel = {d for d, g in relevant.items() if g >= min_grade}
    if not rel:
        return 0.0
    return len(rel & set(ranked[:k])) / min(len(rel), k)


def reciprocal_rank(ranked: Sequence[str], relevant: dict[str, int], min_grade: int = 2) -> float:
    for i, d in enumerate(ranked, start=1):
        if relevant.get(d, 0) >= min_grade:
            return 1.0 / i
    return 0.0


def dcg(gains: Sequence[float]) -> float:
    return sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(gains))


def ndcg_at_k(ranked: Sequence[str], relevant: dict[str, int], k: int) -> float:
    actual = dcg([relevant.get(d, 0) for d in ranked[:k]])
    ideal = dcg(sorted(relevant.values(), reverse=True)[:k])
    return actual / ideal if ideal else 0.0


def percentile(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, math.ceil(p / 100 * len(s)) - 1))
    return s[idx]


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def set_prf(predicted: set[str], expected: set[str]) -> tuple[float, float, float]:
    tp = len(predicted & expected)
    p = tp / len(predicted) if predicted else (1.0 if not expected else 0.0)
    r = tp / len(expected) if expected else (1.0 if not predicted else 0.0)
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f
