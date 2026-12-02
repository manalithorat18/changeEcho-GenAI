"""Evidence-based classification of observed test outcomes."""
from __future__ import annotations

import time
from typing import Any, Dict, List

from src.agents.base import AgentResult, AgentState, AgentStatus, BaseAgent


class TestVerificationAgent(BaseAgent):
    """Separates confirmed baseline regressions from unverified failures."""

    def __init__(self):
        super().__init__(
            name="test_verification",
            description="Classifies sandbox outcomes using baseline and modified test evidence.",
        )

    def run(self, state: AgentState) -> AgentResult:
        started = time.time()
        report = state.agent_results.get("report_data")
        report_data = report.data if report else {}
        selected_comparison = report_data.get("test_comparison") or {}
        proposal_comparison = report_data.get("proposal_comparison") or {}
        findings: List[Dict[str, Any]] = []
        evidence_ids: List[str] = []

        comparisons = (
            ("selected", selected_comparison),
            ("generated", proposal_comparison),
        )
        for source, comparison in comparisons:
            if comparison.get("status") != "completed":
                continue
            for item in comparison.get("comparisons", []):
                baseline = item.get("baseline_status", "NO RESULT")
                modified = item.get("modified_status", "NO RESULT")
                classification = self._classify(baseline, modified)
                finding = {
                    "source": source,
                    "test_name": item.get("test_name", "unnamed test"),
                    "baseline_status": baseline,
                    "modified_status": modified,
                    "classification": classification,
                    "proposal_id": item.get("proposal_id"),
                }
                findings.append(finding)
                evidence = state.add_evidence(
                    source_type="PYTEST_COMPARISON",
                    location=finding["test_name"],
                    snippet=f"baseline={baseline}; modified={modified}",
                    description=f"Observed {classification.lower().replace('_', ' ')} for {finding['test_name']}.",
                    metadata=finding,
                    prefix="ev_verify",
                )
                evidence_ids.append(evidence.id)

        execution = report_data.get("test_execution", {})
        execution = execution or {}
        execution_results = execution.get("results", {})
        proposal_comparison_ids = {
            item.get("proposal_id")
            for item in proposal_comparison.get("comparisons", [])
        }
        compared_names = {
            (item["source"], item["test_name"])
            for item in findings
            if item["source"] == "selected"
        }
        for test_name, modified in execution_results.items():
            if ("selected", test_name) in compared_names:
                continue
            classification = (
                "OBSERVED_FAILURE_UNVERIFIED" if modified == "FAILED"
                else "PASSED_MODIFIED_ONLY" if modified == "PASSED"
                else "INCONCLUSIVE"
            )
            finding = {
                "source": "selected",
                "test_name": test_name,
                "baseline_status": "NOT_RUN",
                "modified_status": modified,
                "classification": classification,
                "proposal_id": None,
            }
            findings.append(finding)
            evidence = state.add_evidence(
                source_type="PYTEST_RESULT",
                location=test_name,
                snippet=f"modified={modified}; baseline=NOT_RUN",
                description=f"The modified-project outcome is {modified}; no baseline result is available to confirm regression status.",
                metadata=finding,
                prefix="ev_verify",
            )
            evidence_ids.append(evidence.id)

        for proposal in report_data.get("proposed_tests") or []:
            if (
                proposal.get("test_id") in proposal_comparison_ids
                or proposal.get("comparison_result")
                or not proposal.get("execution_result")
            ):
                continue
            outcome = proposal["execution_result"]
            status = outcome.get("status", "NO RESULT")
            classification = (
                "OBSERVED_FAILURE_UNVERIFIED" if status == "FAILED"
                else "PASSED_MODIFIED_ONLY" if status == "PASSED"
                else "INCONCLUSIVE"
            )
            finding = {
                "source": "generated",
                "test_name": proposal.get("test_name", "unnamed proposal"),
                "baseline_status": "NOT_RUN",
                "modified_status": status,
                "classification": classification,
                "proposal_id": proposal.get("test_id"),
            }
            findings.append(finding)
            evidence = state.add_evidence(
                source_type="PYTEST_RESULT",
                location=finding["test_name"],
                snippet=f"modified={status}; baseline=NOT_RUN",
                description=f"The generated test outcome is {status}; baseline behavior remains unverified.",
                metadata=finding,
                prefix="ev_verify",
            )
            evidence_ids.append(evidence.id)

        counts = {
            classification: sum(item["classification"] == classification for item in findings)
            for classification in (
                "CONFIRMED_REGRESSION",
                "REGRESSION_CLEARED",
                "PASSED_IN_BOTH",
                "FAILED_IN_BOTH",
                "OBSERVED_FAILURE_UNVERIFIED",
                "PASSED_MODIFIED_ONLY",
                "INCONCLUSIVE",
            )
        }
        has_comparison = any(
            comparison.get("status") == "completed"
            for comparison in (selected_comparison, proposal_comparison)
        )
        if has_comparison:
            summary = (
                f"Observed {counts['CONFIRMED_REGRESSION']} confirmed regression(s) in baseline comparisons; "
                f"{counts['OBSERVED_FAILURE_UNVERIFIED']} modified-only failure(s) remain unverified."
            )
        elif findings:
            summary = (
                f"Observed {counts['OBSERVED_FAILURE_UNVERIFIED']} modified-only failure(s); "
                "baseline comparison is required to confirm regressions."
            )
        else:
            summary = "No sandbox outcomes have been collected; predicted risks remain unverified."
        result = AgentResult(
            agent_name=self.name,
            status=AgentStatus.COMPLETED,
            summary=summary,
            data={
                "findings": findings,
                "counts": counts,
                "comparison_available": has_comparison,
                "execution_observed": bool(findings),
            },
            evidence_ids=evidence_ids,
            execution_time_ms=(time.time() - started) * 1000,
            source="DETERMINISTIC_TEST_EVIDENCE",
        )
        state.log_event(self.name, summary, counts)
        return result

    @staticmethod
    def _classify(baseline: str, modified: str) -> str:
        if baseline == "PASSED" and modified == "FAILED":
            return "CONFIRMED_REGRESSION"
        if baseline == "FAILED" and modified == "PASSED":
            return "REGRESSION_CLEARED"
        if baseline == modified == "PASSED":
            return "PASSED_IN_BOTH"
        if baseline == modified == "FAILED":
            return "FAILED_IN_BOTH"
        return "INCONCLUSIVE"
