"""Cautious release-risk summary derived from test and analysis evidence."""
from __future__ import annotations

import time
from typing import Any, Dict

from src.agents.base import AgentResult, AgentState, AgentStatus, BaseAgent


class ReleaseRiskAgent(BaseAgent):
    """Combines observed verification, predicted risks, and test coverage gaps."""

    def __init__(self):
        super().__init__(
            name="release_risk",
            description="Summarizes release blockers, unverified risks, and uncovered tests.",
        )

    def run(self, state: AgentState) -> AgentResult:
        started = time.time()
        report_result = state.agent_results.get("report_data")
        report = report_result.data if report_result else {}
        strategy_result = state.agent_results.get("test_strategy")
        strategy = strategy_result.data if strategy_result else {}
        verification_result = state.agent_results.get("test_verification")
        verification = verification_result.data if verification_result else {}
        findings = verification.get("findings", [])
        verification_counts = verification.get("counts", {})

        selected = report.get("selected_tests", strategy.get("selected_tests", []))
        strategy_plan = strategy.get("test_plan", [])
        candidates = report.get(
            "candidate_tests",
            [item.get("test_name") for item in strategy_plan if item.get("test_name")],
        )
        selected_names = {
            item.get("test_name") if isinstance(item, dict) else item
            for item in selected
        }
        executed_names = {
            item["test_name"]
            for item in findings
            if item["source"] == "selected"
            and item["classification"] != "INCONCLUSIVE"
        }
        unexecuted_selected = sorted(name for name in selected_names if name and name not in executed_names)

        risks = report.get("risks", [])
        if not risks:
            understanding_result = state.agent_results.get("change_understanding")
            understanding = understanding_result.data if understanding_result else {}
            if understanding.get("unintended_risk"):
                risks = [{
                    "function": ", ".join(
                        item.get("function_name", "")
                        for item in understanding.get("modified_functions", [])
                        if item.get("function_name")
                    ) or "changed code",
                    "what_might_break": understanding["unintended_risk"],
                    "why_it_could_break": understanding.get("intended_change", ""),
                }]
        workflows = report.get("affected_workflows", [])
        if not workflows:
            impact_result = state.agent_results.get("impact_investigation")
            impact = impact_result.data if impact_result else {}
            workflows = [
                item.get("workflow_name", "")
                for item in impact.get("workflow_impacts", [])
                if item.get("workflow_name")
            ]
        confirmed = verification_counts.get("CONFIRMED_REGRESSION", 0)
        unverified_failures = verification_counts.get("OBSERVED_FAILURE_UNVERIFIED", 0)
        inconclusive = verification_counts.get("INCONCLUSIVE", 0)
        has_observations = bool(findings)

        if confirmed:
            status = "CONFIRMED_REGRESSIONS"
            recommendation = (
                f"Do not treat this change as release-ready: {confirmed} regression(s) were observed "
                "on the modified project after passing on the baseline. Investigate and resolve or explicitly accept them; "
                "remaining test coverage does not guarantee release safety."
            )
        elif not has_observations:
            status = "UNVERIFIED"
            recommendation = (
                "No test outcomes have been collected. Run selected tests and compare against the baseline "
                "before making a release decision."
            )
        elif not verification.get("comparison_available"):
            status = "REVIEW_REQUIRED"
            recommendation = (
                "Tests ran on the modified project only. Compare them against the baseline before concluding "
                "whether observed behavior is a regression."
            )
        elif unverified_failures or inconclusive or unexecuted_selected:
            status = "REVIEW_REQUIRED"
            recommendation = (
                "Review the remaining failures and coverage gaps. Modified-only failures are observed, "
                "but cannot be called regressions without matching baseline outcomes."
            )
        else:
            status = "NO_CONFIRMED_REGRESSIONS"
            recommendation = (
                "No regression was confirmed in the tests compared. This is not a release-safety guarantee; "
                "review uncovered workflows and remaining risks."
            )

        gap_names = sorted(set(candidates) - selected_names)
        gap_items = [
            {
                "test_name": name,
                "reason": "Not selected within the current test budget; coverage is not established.",
            }
            for name in gap_names
        ]
        gap_items.extend(
            {
                "test_name": name,
                "reason": "Selected for execution but no comparable test outcome has been recorded.",
            }
            for name in unexecuted_selected
        )
        predicted_risks = [
            {
                "function": risk.get("function", "unknown"),
                "summary": risk.get("what_might_break", risk.get("what_changed", "Potential behavior risk identified by static or semantic analysis.")),
                "evidence": risk.get("why_it_could_break", ""),
                "observed": False,
            }
            for risk in risks
        ]

        summary = (
            f"{status.replace('_', ' ').title()}: {confirmed} confirmed regression(s), "
            f"{len(gap_items)} uncovered or unverified test(s), and {len(predicted_risks)} predicted risk(s)."
        )
        data: Dict[str, Any] = {
            "status": status,
            "summary": summary,
            "recommendation": recommendation,
            "confirmed_regressions": confirmed,
            "unverified_failures": unverified_failures,
            "inconclusive_results": inconclusive,
            "observations_available": has_observations,
            "predicted_risks": predicted_risks,
            "untested_workflows": sorted(workflows),
            "coverage_gaps": gap_items,
            "evidence_ids": verification_result.evidence_ids if verification_result else [],
        }
        result = AgentResult(
            agent_name=self.name,
            status=AgentStatus.COMPLETED,
            summary=summary,
            data=data,
            evidence_ids=data["evidence_ids"],
            execution_time_ms=(time.time() - started) * 1000,
            source="DETERMINISTIC_RELEASE_EVIDENCE",
        )
        state.log_event(self.name, summary, {
            "status": status,
            "confirmed_regressions": confirmed,
            "coverage_gaps": len(gap_items),
        })
        return result
