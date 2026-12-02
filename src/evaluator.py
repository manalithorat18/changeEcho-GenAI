"""
Evaluator module: Benchmark engine comparing ChangeEcho against Baselines.
Evaluates:
- Baseline A: Conventional Dependency-Based Test Selection
- Baseline B: LLM-Only Test Selection
- Proposed: ChangeEcho (Tri-Signal Fusion)
Reports observed failures and, when known regression test IDs are supplied,
verified detection recall and efficiency.
"""
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

from rich.console import Console
from rich.table import Table

from src.test_runner import TestRunner, ExecutionSummary
from src.test_selector import TestSelector, TestSelectionResult


@dataclass
class ApproachMetrics:
    approach_name: str
    tests_executed: int
    observed_failure_count: int
    observed_failed_test_names: List[str]
    regressions_detected: Optional[int]
    total_known_regressions: Optional[int]
    detection_rate_pct: Optional[float]
    detection_efficiency: Optional[float]
    execution_time_seconds: float
    detected_test_names: List[str] = field(default_factory=list)


@dataclass
class BenchmarkEvaluationReport:
    approaches: Dict[str, ApproachMetrics] = field(default_factory=dict)
    winner_approach: Optional[str] = None
    ground_truth_available: bool = False
    efficiency_gain_over_baseline_a_pct: Optional[float] = None
    efficiency_gain_over_baseline_b_pct: Optional[float] = None


class Evaluator:
    """Runs comparative evaluation between ChangeEcho and Baselines A & B."""

    def __init__(self, test_runner: TestRunner, test_selector: TestSelector):
        self.runner = test_runner
        self.selector = test_selector
        self.console = Console()

    def run_comparative_experiment(
        self,
        candidate_tests: List[str],
        dep_scores: Dict[str, float],
        trace_scores: Dict[str, float],
        llm_scores: Dict[str, float],
        test_file_path: str,
        known_regression_tests: Optional[Set[str]] = None,
        budget_limit: Optional[int] = None
    ) -> BenchmarkEvaluationReport:
        """Compare observed test results, using regression recall only with supplied ground truth."""
        known_tests = set(known_regression_tests or ())
        unknown_tests = known_tests.difference(candidate_tests)
        if unknown_tests:
            raise ValueError(
                "Known regression test IDs are not candidates: "
                + ", ".join(sorted(unknown_tests)[:10])
            )
        report = BenchmarkEvaluationReport(ground_truth_available=bool(known_tests))

        configs = [
            ("Baseline A (Dependency-Only)", "BASELINE_A_DEP_ONLY"),
            ("Baseline B (LLM-Only)", "BASELINE_B_LLM_ONLY"),
            ("ChangeEcho (Tri-Signal Fusion)", "CHANGEECHO_TRI_SIGNAL"),
        ]

        for display_name, strategy in configs:
            # Select tests according to approach strategy
            sel_res = self.selector.fuse_and_select(
                candidate_tests=candidate_tests,
                dep_scores=dep_scores,
                trace_scores=trace_scores,
                llm_scores=llm_scores,
                strategy=strategy,
                budget_limit=budget_limit
            )

            test_names = [t.test_name for t in sel_res.selected_tests]
            exec_summary = self.runner.run_selected_tests(test_names, test_file_path)

            observed_failures = sorted({
                result.test_name
                for result in exec_summary.detected_regressions
            })
            detected_names = sorted(set(observed_failures).intersection(known_tests))
            detected_count = len(detected_names) if known_tests else None
            det_rate = (
                round((len(detected_names) / len(known_tests)) * 100.0, 1)
                if known_tests else None
            )
            if known_tests:
                efficiency = (
                    round(len(detected_names) / exec_summary.total_tests_run, 3)
                    if exec_summary.total_tests_run else 0.0
                )
            else:
                efficiency = None

            metrics = ApproachMetrics(
                approach_name=display_name,
                tests_executed=exec_summary.total_tests_run,
                observed_failure_count=len(observed_failures),
                observed_failed_test_names=observed_failures,
                regressions_detected=detected_count,
                total_known_regressions=len(known_tests) if known_tests else None,
                detection_rate_pct=det_rate,
                detection_efficiency=efficiency,
                execution_time_seconds=exec_summary.total_duration_seconds,
                detected_test_names=detected_names,
            )
            report.approaches[display_name] = metrics

        if known_tests:
            self._set_comparative_outcomes(report)
        return report

    @staticmethod
    def _set_comparative_outcomes(report: BenchmarkEvaluationReport) -> None:
        """Only declare a winner when verified detection and efficiency metrics break the tie."""
        approaches = report.approaches
        proposed = approaches["ChangeEcho (Tri-Signal Fusion)"]
        baseline_a = approaches["Baseline A (Dependency-Only)"]
        baseline_b = approaches["Baseline B (LLM-Only)"]

        for baseline, attribute in (
            (baseline_a, "efficiency_gain_over_baseline_a_pct"),
            (baseline_b, "efficiency_gain_over_baseline_b_pct"),
        ):
            if baseline.detection_efficiency and proposed.detection_efficiency is not None:
                gain = round(
                    (proposed.detection_efficiency - baseline.detection_efficiency)
                    / baseline.detection_efficiency * 100.0,
                    1,
                )
                setattr(report, attribute, gain)

        ranking = {
            name: (metrics.detection_rate_pct or 0.0, metrics.detection_efficiency or 0.0)
            for name, metrics in approaches.items()
        }
        best_score = max(ranking.values(), default=(0.0, 0.0))
        leaders = [name for name, score in ranking.items() if score == best_score]
        if best_score[0] > 0 and len(leaders) == 1:
            report.winner_approach = leaders[0]

    def display_evaluation_table(self, report: BenchmarkEvaluationReport) -> None:
        """Display observed outcomes and verified detection metrics when ground truth exists."""
        table = Table(
            title="[bold green]ChangeEcho Comparative Evaluation Benchmark[/bold green]",
            show_lines=True
        )
        table.add_column("Approach", style="cyan", no_wrap=True)
        table.add_column("Tests Executed", justify="center")
        table.add_column("Observed Failures", justify="center", style="red")
        table.add_column("Known Regressions Caught", justify="center")
        table.add_column("Detection Rate (%)", justify="center")
        table.add_column("Efficiency (Regressions / Test)", justify="center", style="bold yellow")
        table.add_column("Execution Time (s)", justify="center")

        for name, metrics in report.approaches.items():
            is_winner = name == report.winner_approach
            style_row = "bold" if is_winner else ""
            table.add_row(
                name + (" [WINNER]" if is_winner else ""),
                str(metrics.tests_executed),
                str(metrics.observed_failure_count),
                str(metrics.regressions_detected) if metrics.regressions_detected is not None else "N/A",
                f"{metrics.detection_rate_pct}%" if metrics.detection_rate_pct is not None else "N/A",
                f"{metrics.detection_efficiency:.3f}" if metrics.detection_efficiency is not None else "N/A",
                f"{metrics.execution_time_seconds}s",
                style=style_row
            )

        self.console.print(table)
        if report.winner_approach:
            self.console.print(f"[bold green]Verified winner:[/bold green] {report.winner_approach}")
        elif not report.ground_truth_available:
            self.console.print(
                "[yellow]No winner declared: provide known regression test IDs to measure detection rate.[/yellow]"
            )
        else:
            self.console.print("[yellow]No clear winner: the verified results are tied or no regressions were detected.[/yellow]")

    def save_evaluation_json(self, report: BenchmarkEvaluationReport, output_path: str) -> None:
        """Saves evaluation metrics to JSON file."""
        data = {
            "winner_approach": report.winner_approach,
            "ground_truth_available": report.ground_truth_available,
            "efficiency_gain_over_baseline_a_pct": report.efficiency_gain_over_baseline_a_pct,
            "efficiency_gain_over_baseline_b_pct": report.efficiency_gain_over_baseline_b_pct,
            "approaches": {k: asdict(v) for k, v in report.approaches.items()}
        }
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
