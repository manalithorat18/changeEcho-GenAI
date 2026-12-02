"""Test-ranking strategies compared by the benchmark.

Every strategy yields a score per test; ranking = descending score with a seeded random
tie-break (so no strategy benefits from alphabetical order). Strategies in ``DIVERSIFIED``
are additionally re-ranked with ``diversity_rerank``.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Callable, Dict, List

from src.config import ChangeEchoConfig
from src.test_selector import TestSelector, cost_adjust, diversity_rerank


@dataclass
class Signals:
    tests: List[str]
    dep: Dict[str, float]
    trace: Dict[str, float]          # function-level (v1)
    line: Dict[str, float]           # changed-line coverage (v2)
    sem: Dict[str, float]
    legacy: Dict[str, float]
    durations: Dict[str, float] = field(default_factory=dict)


def _fusion(sig: Signals, w_dep: float, w_trace: float, w_sem: float, trace=None) -> Dict[str, float]:
    """Score through ChangeEcho's own TestSelector so the benchmark exercises the real fusion code."""
    cfg = ChangeEchoConfig(weight_dependency=w_dep, weight_trace=w_trace, weight_llm=w_sem)
    res = TestSelector(cfg).fuse_and_select(
        sig.tests, sig.dep, sig.trace if trace is None else trace, sig.sem, budget_limit=len(sig.tests)
    )
    return {t.test_name: t.total_score for t in res.all_scored_tests}


def _v2(sig: Signals, w_dep=0.30, w_line=0.35, w_sem=0.35) -> Dict[str, float]:
    return _fusion(sig, w_dep, w_line, w_sem, trace=sig.line)


V1 = "ChangeEcho v1 (function trace, 0.30/0.35/0.35)"
V2 = "ChangeEcho v2 (line coverage, 0.30/0.35/0.35)"
V2_COST = "ChangeEcho v2 + cost-aware"
V2_DIV = "ChangeEcho v2 + diversity"
V2_BOTH = "ChangeEcho v2 + diversity + cost-aware"

STRATEGIES: Dict[str, Callable[[Signals], Dict[str, float]]] = {
    "Random": lambda s: {t: 0.0 for t in s.tests},
    "Dependency-only (static)": lambda s: dict(s.dep),
    "Function-trace-only": lambda s: dict(s.trace),
    "Line-coverage-only": lambda s: dict(s.line),
    "Semantic-only (lexical proxy)": lambda s: dict(s.sem),
    "LLM-only (legacy name heuristic)": lambda s: dict(s.legacy),
    V1: lambda s: _fusion(s, 0.30, 0.35, 0.35),
    V2: _v2,
    V2_COST: lambda s: cost_adjust(_v2(s), s.durations),
    V2_DIV: _v2,
    V2_BOTH: lambda s: cost_adjust(_v2(s), s.durations),
    "  v2 minus dependency": lambda s: _v2(s, 0.0, 0.35, 0.35),
    "  v2 minus line coverage": lambda s: _v2(s, 0.30, 0.0, 0.35),
    "  v2 minus semantic": lambda s: _v2(s, 0.30, 0.35, 0.0),
}
DIVERSIFIED = {V2_DIV, V2_BOTH}
PROPOSED = V2


def rank(scores: Dict[str, float], seed: int, diversify: bool = False) -> List[str]:
    rng = random.Random(seed)
    keys = {t: rng.random() for t in scores}
    if diversify:
        return diversity_rerank(scores, tie_keys=keys, penalty=0.5)
    return sorted(scores, key=lambda t: (-scores[t], keys[t]))
