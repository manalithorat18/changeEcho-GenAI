from types import SimpleNamespace

import pytest

from src.evaluator import Evaluator
from src.test_runner import ExecutionSummary, TestResultItem as ResultItem


class FakeSelector:
    selected_by_strategy = {
        "BASELINE_A_DEP_ONLY": "test_passes",
        "BASELINE_B_LLM_ONLY": "test_passes",
        "CHANGEECHO_TRI_SIGNAL": "test_regression",
    }

    def __init__(self, selected_by_strategy=None):
        self.strategies = selected_by_strategy or self.selected_by_strategy

    def fuse_and_select(self, candidate_tests, **kwargs):
        test_name = self.strategies[kwargs["strategy"]]
        return SimpleNamespace(selected_tests=[SimpleNamespace(test_name=test_name)])


class FakeRunner:
    def run_selected_tests(self, test_names, test_file_path):
        failed = [
            ResultItem(name, "FAILED", 0.1, is_regression=True)
            for name in test_names
            if name == "test_regression"
        ]
        return ExecutionSummary(
            total_tests_run=len(test_names),
            passed_count=len(test_names) - len(failed),
            failed_count=len(failed),
            total_duration_seconds=0.1,
            detected_regressions=failed,
            results=failed,
        )


def _evaluate(known_regression_tests=None, selected_by_strategy=None):
    evaluator = Evaluator(FakeRunner(), FakeSelector(selected_by_strategy))
    return evaluator.run_comparative_experiment(
        candidate_tests=["test_passes", "test_regression"],
        dep_scores={},
        trace_scores={},
        llm_scores={},
        test_file_path="tests/test_sample.py",
        known_regression_tests=known_regression_tests,
        budget_limit=1,
    )


def test_evaluator_reports_observed_failures_without_claiming_unverified_regressions():
    report = _evaluate()
    proposed = report.approaches["ChangeEcho (Tri-Signal Fusion)"]

    assert proposed.observed_failure_count == 1
    assert proposed.observed_failed_test_names == ["test_regression"]
    assert proposed.regressions_detected is None
    assert proposed.detection_rate_pct is None
    assert proposed.detection_efficiency is None
    assert report.ground_truth_available is False
    assert report.winner_approach is None


def test_evaluator_uses_known_regression_tests_to_choose_a_unique_winner():
    report = _evaluate({"test_regression"})
    proposed = report.approaches["ChangeEcho (Tri-Signal Fusion)"]

    assert proposed.regressions_detected == 1
    assert proposed.total_known_regressions == 1
    assert proposed.detection_rate_pct == 100.0
    assert proposed.detection_efficiency == 1.0
    assert report.ground_truth_available is True
    assert report.winner_approach == "ChangeEcho (Tri-Signal Fusion)"


def test_evaluator_does_not_choose_a_winner_when_verified_results_tie():
    selection = {
        "BASELINE_A_DEP_ONLY": "test_passes",
        "BASELINE_B_LLM_ONLY": "test_regression",
        "CHANGEECHO_TRI_SIGNAL": "test_regression",
    }

    report = _evaluate({"test_regression"}, selection)

    assert report.winner_approach is None


def test_evaluator_rejects_ground_truth_names_outside_candidate_suite():
    with pytest.raises(ValueError, match="Known regression test IDs are not candidates"):
        _evaluate({"not_a_candidate"})
