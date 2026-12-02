"""Ranking metrics and bootstrap confidence intervals."""
from __future__ import annotations

import random
from typing import Dict, List, Sequence, Set, Tuple


def first_fail_position(ranking: Sequence[str], failing: Set[str]) -> int:
    for i, t in enumerate(ranking, 1):
        if t in failing:
            return i
    return len(ranking) + 1


def resolve_budgets(specs: Sequence[str], n: int) -> List[Tuple[str, int]]:
    """'3' -> ('3', 3); '10%' -> ('10%', ceil(0.10*n)), never below 1 or above n."""
    out = []
    for sp in specs:
        sp = str(sp).strip()
        k = -(-int(sp[:-1]) * n // 100) if sp.endswith("%") else int(sp)
        out.append((sp, max(1, min(k, n))))
    return out


def metrics_for(ranking: Sequence[str], failing: Set[str], budgets: Sequence[Tuple[str, int]]) -> Dict[str, float]:
    n = len(ranking)
    pos = first_fail_position(ranking, failing)
    out: Dict[str, float] = {
        "apfd": (1.0 - pos / n + 1.0 / (2 * n)) if pos <= n else 0.0,
        "first_fail_rank": float(pos if pos <= n else n + 1),
    }
    for label, k in budgets:
        kk = min(k, n)
        hits = len(failing.intersection(ranking[:kk]))
        out[f"detect@{label}"] = 1.0 if hits > 0 else 0.0
        out[f"recall@{label}"] = hits / len(failing) if failing else 0.0
        out[f"precision@{label}"] = hits / kk if kk else 0.0
    return out


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def bootstrap_ci(xs: Sequence[float], iters: int = 2000, seed: int = 0, alpha: float = 0.05) -> Tuple[float, float]:
    if not xs:
        return (0.0, 0.0)
    rng = random.Random(seed)
    n = len(xs)
    means = sorted(mean([xs[rng.randrange(n)] for _ in range(n)]) for _ in range(iters))
    return (means[int(alpha / 2 * iters)], means[int((1 - alpha / 2) * iters) - 1])


def paired_diff_ci(a: Sequence[float], b: Sequence[float], iters: int = 2000, seed: int = 0) -> Tuple[float, float, float]:
    """Mean paired difference (a-b) with bootstrap 95% CI."""
    d = [x - y for x, y in zip(a, b)]
    lo, hi = bootstrap_ci(d, iters, seed)
    return mean(d), lo, hi


def win_tie_loss(a: Sequence[float], b: Sequence[float], eps: float = 1e-9) -> Tuple[int, int, int]:
    w = sum(1 for x, y in zip(a, b) if x > y + eps)
    l = sum(1 for x, y in zip(a, b) if y > x + eps)
    return w, len(a) - w - l, l
