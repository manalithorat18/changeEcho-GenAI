"""
Test Selector module: Tri-Signal Fusion Engine.
Fuses Static Dependency Graph, Dynamic Execution Traces, and GenAI Semantic Reasoning
to rank and select a minimal, high-value regression test suite.
Also provides baseline selection methods for experimental evaluation.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from src.config import DEFAULT_CONFIG, ChangeEchoConfig


@dataclass
class ScoredTest:
    test_name: str
    total_score: float
    score_dep: float
    score_trace: float
    score_llm: float
    rank: int = 0
    selection_rationale: str = ""


@dataclass
class TestSelectionResult:
    selected_tests: List[ScoredTest] = field(default_factory=list)
    all_scored_tests: List[ScoredTest] = field(default_factory=list)
    total_candidates: int = 0
    selection_ratio: float = 0.0
    strategy: str = "CHANGEECHO_TRI_SIGNAL"


class TestSelector:
    """Fuses static, dynamic, and semantic signals to prioritize tests."""
    __test__ = False

    def __init__(self, config: Optional[ChangeEchoConfig] = None):
        self.config = config or DEFAULT_CONFIG

    def fuse_and_select(
        self,
        candidate_tests: List[str],
        dep_scores: Dict[str, float],
        trace_scores: Dict[str, float],
        llm_scores: Dict[str, float],
        strategy: str = "CHANGEECHO_TRI_SIGNAL",
        budget_limit: Optional[int] = None
    ) -> TestSelectionResult:
        """
        Calculates priority scores for all candidate tests according to the chosen strategy:
        - 'CHANGEECHO_TRI_SIGNAL': Fuses dependency, trace, and LLM signals.
        - 'BASELINE_A_DEP_ONLY': Prioritizes purely on dependency graph proximity.
        - 'BASELINE_B_LLM_ONLY': Prioritizes purely on LLM semantic predictions.
        """
        w_dep = self.config.weight_dependency
        w_trace = self.config.weight_trace
        w_llm = self.config.weight_llm

        if strategy == "BASELINE_A_DEP_ONLY":
            w_dep, w_trace, w_llm = 1.0, 0.0, 0.0
        elif strategy == "BASELINE_B_LLM_ONLY":
            w_dep, w_trace, w_llm = 0.0, 0.0, 1.0

        scored_list: List[ScoredTest] = []

        for test in candidate_tests:
            s_dep = dep_scores.get(test, 0.0)
            s_trace = trace_scores.get(test, 0.0)
            s_llm = llm_scores.get(test, 0.0)

            total = (w_dep * s_dep) + (w_trace * s_trace) + (w_llm * s_llm)
            total = round(total, 4)

            rationale = self._generate_rationale(test, s_dep, s_trace, s_llm, strategy)

            scored_list.append(
                ScoredTest(
                    test_name=test,
                    total_score=total,
                    score_dep=s_dep,
                    score_trace=s_trace,
                    score_llm=s_llm,
                    selection_rationale=rationale
                )
            )

        # Use all available scores as tie-breakers so equal priorities are stable.
        scored_list.sort(
            key=lambda item: (
                -item.total_score,
                -item.score_llm,
                -item.score_trace,
                -item.score_dep,
                item.test_name,
            )
        )

        for i, item in enumerate(scored_list, 1):
            item.rank = i

        # Strategy-specific threshold for minimal suite selection
        if strategy == "CHANGEECHO_TRI_SIGNAL":
            cutoff = self.config.min_selection_score
        elif strategy == "BASELINE_A_DEP_ONLY":
            cutoff = 0.40  # Selects all structurally reachable callers/callees
        elif strategy == "BASELINE_B_LLM_ONLY":
            cutoff = 0.65  # Selects LLM-flagged tests
        else:
            cutoff = self.config.min_selection_score

        # Filter by threshold or budget
        limit = budget_limit or self.config.max_test_suite_size
        selected = [t for t in scored_list if t.total_score >= cutoff]

        # In case the threshold is strict, ensure at least the top candidate is kept
        if not selected and scored_list:
            selected = [scored_list[0]]

        selected = selected[:limit]

        ratio = round(len(selected) / len(candidate_tests), 3) if candidate_tests else 0.0

        return TestSelectionResult(
            selected_tests=selected,
            all_scored_tests=scored_list,
            total_candidates=len(candidate_tests),
            selection_ratio=ratio,
            strategy=strategy
        )

    def _generate_rationale(
        self,
        test_name: str,
        s_dep: float,
        s_trace: float,
        s_llm: float,
        strategy: str
    ) -> str:
        parts = []
        if strategy == "CHANGEECHO_TRI_SIGNAL":
            if s_llm >= 0.8:
                parts.append("High LLM boundary/semantic risk")
            if s_trace >= 0.8:
                parts.append("Direct runtime execution hit")
            elif s_trace >= 0.4:
                parts.append("Workflow execution hit")
            if s_dep >= 0.5:
                parts.append("Close call-graph proximity")
            if not parts:
                parts.append("Low combined signal relevance")
        elif strategy == "BASELINE_A_DEP_ONLY":
            parts.append(f"Graph dependency score: {s_dep}")
        elif strategy == "BASELINE_B_LLM_ONLY":
            parts.append(f"LLM predicted score: {s_llm}")

        return "; ".join(parts)


# ---------------------------------------------------------------------------
# Budget-aware re-ranking helpers
# ---------------------------------------------------------------------------
def default_group_key(test_name: str) -> str:
    """Group parametrized variants of one test: ``a.py::T::test_x[1]`` -> ``a.py::T::test_x``."""
    return test_name.split("[", 1)[0]


def cost_adjust(
    scores: Dict[str, float],
    durations: Dict[str, float],
    alpha: float = 0.5,
) -> Dict[str, float]:
    """Discount slow tests: ``score / (1 + duration / median_duration) ** alpha``.

    ``alpha`` = 0 disables the adjustment; larger values favour fast tests more strongly.
    Tests with unknown duration are treated as median-cost.
    """
    known = sorted(d for d in durations.values() if d and d > 0)
    median = known[len(known) // 2] if known else 1.0
    out: Dict[str, float] = {}
    for name, score in scores.items():
        d = durations.get(name) or median
        out[name] = score / ((1.0 + d / median) ** alpha)
    return out


def diversity_rerank(
    scores: Dict[str, float],
    tie_keys: Optional[Dict[str, float]] = None,
    penalty: float = 0.5,
    group_key=default_group_key,
    window: int = 200,
) -> List[str]:
    """Greedy re-ranking that spreads a small budget across *different* tests.

    After a test is chosen, every remaining test in the same group (e.g. other
    parametrizations of the same test function) has its score multiplied by
    ``(1 - penalty)``. Only the top ``window`` tests are re-ranked; the rest keep
    their order. A test with a high score is still preferred over a redundant one,
    but a redundant copy no longer crowds out a distinct test with a similar score.
    """
    tie_keys = tie_keys or {}
    order = sorted(scores, key=lambda t: (-scores[t], tie_keys.get(t, 0.0), t))
    head, tail = order[:window], order[window:]
    remaining = {t: scores[t] for t in head}
    chosen_groups: Dict[str, int] = {}
    result: List[str] = []
    while remaining:
        best = max(
            remaining,
            key=lambda t: (
                remaining[t] * ((1.0 - penalty) ** chosen_groups.get(group_key(t), 0)),
                -tie_keys.get(t, 0.0),
            ),
        )
        result.append(best)
        chosen_groups[group_key(best)] = chosen_groups.get(group_key(best), 0) + 1
        del remaining[best]
    return result + tail


def prefix_within_time(ranking: List[str], durations: Dict[str, float], budget_seconds: float) -> List[str]:
    """Longest ranked prefix whose summed duration fits ``budget_seconds`` (always at least one test)."""
    out: List[str] = []
    used = 0.0
    for name in ranking:
        d = durations.get(name, 0.0) or 0.0
        if out and used + d > budget_seconds:
            break
        out.append(name)
        used += d
    return out
