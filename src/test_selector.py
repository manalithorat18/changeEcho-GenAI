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

        # Sort descending by total score
        scored_list.sort(key=lambda x: x.total_score, reverse=True)

        for i, item in enumerate(scored_list, 1):
            item.rank = i

        # Strategy-specific threshold for minimal suite selection
        if strategy == "CHANGEECHO_TRI_SIGNAL":
            cutoff = 0.72  # Multi-signal high confidence cutoff for minimal suite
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
