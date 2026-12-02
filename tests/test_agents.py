"""
Unit tests for ChangeEcho Multi-Agent Framework:
Supervisor Agent, Base Agent Architecture, and Change Understanding Agent.
"""
import pytest
from src.agents.base import AgentResult, AgentState, AgentStatus, EvidenceItem, UncertaintyRecord
from src.agents.change_understanding_agent import (
    BoundaryChangeDetail,
    ChangeUnderstandingAgent,
    ChangeUnderstandingData,
)
from src.agents.supervisor import ChangeEchoSupervisor, SupervisorPipelineSummary


def test_agent_state_and_evidence_ledger():
    state = AgentState(project_root="/dummy/root", raw_diff="dummy diff")
    assert state.session_id is not None
    assert len(state.evidence_ledger) == 0

    ev = state.add_evidence(
        source_type="GIT_DIFF",
        location="eligibility.py:12",
        snippet="return student.cgpa > company.min_cgpa",
        description="Changed operator to strictly greater",
        metadata={"operator": ">"}
    )
    assert ev.id == "ev_001"
    assert ev.source_type == "GIT_DIFF"
    assert ev.metadata["operator"] == ">"
    assert len(state.evidence_ledger) == 1

    unc = state.add_uncertainty(
        topic="Untested Boundary",
        level="HIGH",
        reason="No test executes student with exact cutoff CGPA",
        recommendation="Propose a new test case"
    )
    assert unc.level == "HIGH"
    assert len(state.uncertainties) == 1

    state_dict = state.to_dict()
    assert "evidence_ledger" in state_dict
    assert "ev_001" in state_dict["evidence_ledger"]


def test_change_understanding_boundary_mutation():
    diff_text = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa
"""
    agent = ChangeUnderstandingAgent()
    state = AgentState(raw_diff=diff_text)
    result = agent.run(state)

    assert result.status == AgentStatus.COMPLETED
    assert result.agent_name == "change_understanding"
    data = result.data

    assert data["risk_level"] == "CRITICAL"
    assert data["semantic_category"] == "BOUNDARY_CONDITION_CHANGE"
    assert len(data["boundary_changes"]) > 0
    boundary = data["boundary_changes"][0]
    assert boundary["old_operator"] == ">="
    assert boundary["new_operator"] == ">"

    # Intended change and unintended risk must reflect the domain reasoning
    assert "strictly greater" in data["intended_change"] or ">" in data["intended_change"]
    assert "minimum requirement" in data["unintended_risk"] or "threshold" in data["unintended_risk"] or "rejected" in data["unintended_risk"]

    # Evidence ledger should contain evidence items
    assert len(state.evidence_ledger) > 0
    assert any(ev.source_type == "SYNTACTIC_MUTATION" for ev in state.evidence_ledger.values())


def test_change_understanding_condition_deletion():
    diff_text = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -10,2 +10,0 @@
-    if not student.is_active:
-        return False
"""
    agent = ChangeUnderstandingAgent()
    state = AgentState(raw_diff=diff_text)
    result = agent.run(state)

    assert result.status == AgentStatus.COMPLETED
    data = result.data
    assert len(data["condition_mutations"]) > 0
    cond = data["condition_mutations"][0]
    assert cond["kind"] == "DELETED_CONDITION"
    assert "is_active" in cond["old_snippet"]
    assert "guarded" in data["unintended_risk"] or "check" in data["unintended_risk"]


def test_change_understanding_return_mutation():
    diff_text = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return True
+    return False
"""
    agent = ChangeUnderstandingAgent()
    state = AgentState(raw_diff=diff_text)
    result = agent.run(state)

    assert result.status == AgentStatus.COMPLETED
    data = result.data
    assert len(data["return_mutations"]) > 0
    ret = data["return_mutations"][0]
    assert ret["old_return"] == "return True"
    assert ret["new_return"] == "return False"


def test_change_understanding_empty_diff():
    agent = ChangeUnderstandingAgent()
    state = AgentState(raw_diff="")
    result = agent.run(state)

    assert result.status == AgentStatus.COMPLETED
    assert len(state.uncertainties) == 1
    assert state.uncertainties[0].topic == "Empty Git Diff"


def test_supervisor_agent_pipeline():
    supervisor = ChangeEchoSupervisor()
    diff_text = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa
"""
    state, summary = supervisor.analyze_change(diff_text=diff_text)

    assert summary.status == "SUCCESS"
    assert "change_understanding" in summary.agents_run
    assert "impact_investigation" in summary.agents_run
    assert "test_gap" in summary.agents_run
    assert "test_strategy" in summary.agents_run
    assert "test_verification" in summary.agents_run
    assert "release_risk" in summary.agents_run
    assert summary.evidence_count > 0
    assert summary.change_understanding is not None
    assert summary.change_understanding["risk_level"] == "CRITICAL"
    assert summary.impact_investigation is not None
    assert len(summary.impact_investigation["direct_callers"]) > 0
    assert summary.test_gap is not None
    assert len(summary.test_gap["proposed_tests"]) > 0
    assert summary.test_strategy is not None
    assert len(summary.test_strategy["selected_tests"]) > 0
    assert summary.test_verification is not None
    assert summary.test_verification["counts"]["CONFIRMED_REGRESSION"] == 0
    assert summary.release_risk is not None
    assert summary.release_risk["status"] == "UNVERIFIED"
    assert len(summary.execution_log) > 0

    # Verify summary serialization
    summary_dict = summary.to_dict()
    assert summary_dict["session_id"] == state.session_id
    assert summary_dict["status"] == "SUCCESS"
    assert len(summary_dict["evidence_items"]) > 0
    assert "impact_investigation" in summary_dict
    assert "test_gap" in summary_dict
    assert "test_strategy" in summary_dict
    assert "test_verification" in summary_dict
    assert "release_risk" in summary_dict


def test_impact_investigation_call_graph_and_workflows():
    from src.agents import ChangeUnderstandingAgent, ImpactInvestigationAgent

    diff_text = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa
"""
    state = AgentState(raw_diff=diff_text)
    
    # Run change understanding first
    cu_agent = ChangeUnderstandingAgent()
    cu_res = cu_agent.run(state)
    state.agent_results[cu_agent.name] = cu_res

    # Run impact investigation
    impact_agent = ImpactInvestigationAgent()
    impact_res = impact_agent.run(state)

    assert impact_res.status == AgentStatus.COMPLETED
    data = impact_res.data

    # Direct callers of is_eligible: submit_application, get_eligible_students
    assert "submit_application" in data["direct_callers"]
    assert "get_eligible_students" in data["direct_callers"]

    # Workflows inferred
    wf_names = [w["workflow_name"] for w in data["workflow_impacts"]]
    assert any("Application Submission" in wf for wf in wf_names)
    assert any("Candidate Listing" in wf for wf in wf_names)

    # Evidence items logged in state
    call_graph_evs = [ev for ev in state.evidence_ledger.values() if ev.source_type == "CALL_GRAPH"]
    assert len(call_graph_evs) >= 2


def test_impact_investigation_discrepancy_with_traces():
    from src.agents import AgentResult, AgentStatus, ChangeUnderstandingAgent, ImpactInvestigationAgent

    diff_text = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa
"""
    state = AgentState(raw_diff=diff_text)
    
    # Change understanding result
    cu_agent = ChangeUnderstandingAgent()
    state.agent_results[cu_agent.name] = cu_agent.run(state)

    # Simulate traces that only exercised submit_application, but NOT get_eligible_students
    state.agent_results["traces"] = AgentResult(
        agent_name="traces",
        status=AgentStatus.COMPLETED,
        summary="Simulated test traces",
        data={
            "test_application_submission": ["submit_application", "is_eligible"]
        }
    )

    impact_agent = ImpactInvestigationAgent()
    impact_res = impact_agent.run(state)

    data = impact_res.data
    # get_eligible_students was not traced, so discrepancy should be flagged!
    discrepancy_funcs = [d["function_name"] for d in data["discrepancies"]]
    assert "get_eligible_students" in discrepancy_funcs
    assert any(u.topic.startswith("Missing Trace Coverage") for u in state.uncertainties)


def test_test_gap_agent_proposals():
    from src.agents import ChangeUnderstandingAgent, ImpactInvestigationAgent, TestGapAgent

    diff_text = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa
"""
    state = AgentState(raw_diff=diff_text)
    
    # Run upstream agents
    cu_agent = ChangeUnderstandingAgent()
    state.agent_results[cu_agent.name] = cu_agent.run(state)

    impact_agent = ImpactInvestigationAgent()
    state.agent_results[impact_agent.name] = impact_agent.run(state)

    # Run Test Gap Agent
    gap_agent = TestGapAgent()
    gap_res = gap_agent.run(state)

    assert gap_res.status == AgentStatus.COMPLETED
    data = gap_res.data

    # Verify gaps detected
    assert data["total_gaps_identified"] > 0
    gap_kinds = [g["kind"] for g in data["gaps"]]
    assert "MISSING_BOUNDARY_TEST" in gap_kinds

    # Verify proposed tests
    proposed_tests = data["proposed_tests"]
    assert len(proposed_tests) >= 2
    test_names = [t["test_name"] for t in proposed_tests]
    assert any("exact_cutoff_boundary" in name for name in test_names)
    assert any("boundary_exclusion" in name or "counterfactual" in t["category"].lower() for t in proposed_tests for name in [t["test_name"]])

    # Verify code quality of proposed tests
    for t in proposed_tests:
        assert t["code"].startswith("def test_")
        assert "assert " in t["code"]

    # Verify evidence items recorded in state
    gap_evs = [ev for ev in state.evidence_ledger.values() if ev.source_type == "TEST_GAP"]
    assert len(gap_evs) > 0


def test_test_gap_agent_sandboxed_execution():
    from src.agents import ChangeUnderstandingAgent, ImpactInvestigationAgent, TestGapAgent

    diff_text = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa
"""
    state = AgentState(raw_diff=diff_text)
    
    cu_agent = ChangeUnderstandingAgent()
    state.agent_results[cu_agent.name] = cu_agent.run(state)

    impact_agent = ImpactInvestigationAgent()
    state.agent_results[impact_agent.name] = impact_agent.run(state)

    gap_agent = TestGapAgent()
    gap_res = gap_agent.run(state)

    # Pick the exact cutoff boundary proposed test
    boundary_test_dict = next(t for t in gap_res.data["proposed_tests"] if "exact_cutoff" in t["test_name"])
    
    from src.agents.test_gap_agent import GeneratedTestCase
    test_case = GeneratedTestCase(**boundary_test_dict)

    # Execute generated test against currently clean baseline code (returns True for 7.5 >= 7.5)
    outcome = gap_agent.execute_test(test_case)
    assert outcome["status"] == "PASSED"
    assert outcome["duration_seconds"] >= 0.0


def test_test_strategy_prioritization_and_tiers():
    from src.agents import ChangeUnderstandingAgent, ImpactInvestigationAgent, TestStrategyAgent

    diff_text = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa
"""
    state = AgentState(raw_diff=diff_text)
    
    cu_agent = ChangeUnderstandingAgent()
    state.agent_results[cu_agent.name] = cu_agent.run(state)

    impact_agent = ImpactInvestigationAgent()
    state.agent_results[impact_agent.name] = impact_agent.run(state)

    # Run Test Strategy with budget 3
    strat_agent = TestStrategyAgent(budget_limit=3)
    strat_res = strat_agent.run(state)

    assert strat_res.status == AgentStatus.COMPLETED
    data = strat_res.data

    # Should select top 3 tests
    assert len(data["selected_tests"]) == 3
    assert len(data["skipped_tests"]) > 0

    # Boundary test must be Tier 1 and selected
    plan = data["test_plan"]
    boundary_item = next(p for p in plan if "boundary" in p["test_name"])
    assert boundary_item["decision"] == "SELECTED"
    assert boundary_item["tier"] == "TIER_1_CRITICAL"

    # Unrelated profile test must be skipped
    unrelated_item = next(p for p in plan if "profile" in p["test_name"])
    assert unrelated_item["decision"] == "SKIPPED_BELOW_THRESHOLD"
    assert "low relevance" in unrelated_item["explanation"].lower()


def test_test_strategy_constrained_budget_tradeoffs():
    from src.agents import ChangeUnderstandingAgent, ImpactInvestigationAgent, TestStrategyAgent

    diff_text = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa
"""
    state = AgentState(raw_diff=diff_text)
    
    cu_agent = ChangeUnderstandingAgent()
    state.agent_results[cu_agent.name] = cu_agent.run(state)

    impact_agent = ImpactInvestigationAgent()
    state.agent_results[impact_agent.name] = impact_agent.run(state)

    # Intentionally tight budget of 1 test
    strat_agent = TestStrategyAgent(budget_limit=1)
    strat_res = strat_agent.run(state)

    data = strat_res.data
    tradeoff = data["budget_tradeoff"]
    assert tradeoff["coverage_adequacy"] in ("CONSTRAINED", "INSUFFICIENT")
    assert len(tradeoff["compromised_risks"]) > 0

    # Uncertainty should be logged for budget tradeoff
    assert any("Budget" in u.topic for u in state.uncertainties)


def test_test_verification_separates_confirmed_and_unverified_failures():
    from src.agents import TestVerificationAgent

    state = AgentState()
    state.agent_results["report_data"] = AgentResult(
        agent_name="report_data",
        status=AgentStatus.COMPLETED,
        summary="Test evidence",
        data={
            "test_comparison": {
                "status": "completed",
                "comparisons": [
                    {
                        "test_name": "test_cutoff",
                        "baseline_status": "PASSED",
                        "modified_status": "FAILED",
                    },
                    {
                        "test_name": "test_workflow",
                        "baseline_status": "PASSED",
                        "modified_status": "PASSED",
                    },
                ],
            },
            "test_execution": {
                "results": {
                    "test_cutoff": "FAILED",
                    "test_uncompared": "FAILED",
                },
            },
        },
    )

    result = TestVerificationAgent().run(state)

    assert result.status == AgentStatus.COMPLETED
    assert result.data["counts"]["CONFIRMED_REGRESSION"] == 1
    assert result.data["counts"]["PASSED_IN_BOTH"] == 1
    assert result.data["counts"]["OBSERVED_FAILURE_UNVERIFIED"] == 1
    findings = {item["test_name"]: item for item in result.data["findings"]}
    assert findings["test_cutoff"]["classification"] == "CONFIRMED_REGRESSION"
    assert findings["test_uncompared"]["baseline_status"] == "NOT_RUN"
    assert len(result.evidence_ids) == 3


def test_release_risk_reports_regressions_without_claiming_release_safety():
    from src.agents import ReleaseRiskAgent, TestVerificationAgent

    state = AgentState()
    state.agent_results["report_data"] = AgentResult(
        agent_name="report_data",
        status=AgentStatus.COMPLETED,
        summary="Analysis and test results",
        data={
            "selected_tests": [{"test_name": "test_boundary"}],
            "candidate_tests": ["test_boundary", "test_workflow"],
            "affected_workflows": ["Application submission"],
            "risks": [{
                "function": "is_eligible",
                "what_might_break": "Equal-to-threshold students may be rejected.",
                "why_it_could_break": "Comparison changed from >= to >.",
            }],
            "test_comparison": {
                "status": "completed",
                "comparisons": [{
                    "test_name": "test_boundary",
                    "baseline_status": "PASSED",
                    "modified_status": "FAILED",
                }],
            },
        },
    )
    verification = TestVerificationAgent().run(state)
    state.agent_results["test_verification"] = verification

    release = ReleaseRiskAgent().run(state)

    assert release.data["status"] == "CONFIRMED_REGRESSIONS"
    assert release.data["confirmed_regressions"] == 1
    assert release.data["coverage_gaps"] == [{
        "test_name": "test_workflow",
        "reason": "Not selected within the current test budget; coverage is not established.",
    }]
    assert release.data["predicted_risks"][0]["observed"] is False
    assert "does not guarantee release safety" in release.data["recommendation"]


def test_release_risk_without_test_outcomes_is_unverified():
    from src.agents import ReleaseRiskAgent, TestVerificationAgent

    state = AgentState()
    state.agent_results["report_data"] = AgentResult(
        agent_name="report_data",
        status=AgentStatus.COMPLETED,
        summary="Analysis only",
        data={
            "selected_tests": [{"test_name": "test_boundary"}],
            "candidate_tests": ["test_boundary"],
            "risks": [],
        },
    )
    verification = TestVerificationAgent().run(state)
    state.agent_results["test_verification"] = verification

    release = ReleaseRiskAgent().run(state)

    assert release.data["status"] == "UNVERIFIED"
    assert release.data["observations_available"] is False
    assert release.data["coverage_gaps"][0]["test_name"] == "test_boundary"


def test_release_risk_requires_baseline_even_when_modified_tests_pass():
    from src.agents import ReleaseRiskAgent, TestVerificationAgent

    state = AgentState()
    state.agent_results["report_data"] = AgentResult(
        agent_name="report_data",
        status=AgentStatus.COMPLETED,
        summary="Modified-only test result",
        data={
            "selected_tests": [{"test_name": "test_boundary"}],
            "candidate_tests": ["test_boundary"],
            "test_execution": {"results": {"test_boundary": "PASSED"}},
        },
    )
    verification = TestVerificationAgent().run(state)
    state.agent_results["test_verification"] = verification

    release = ReleaseRiskAgent().run(state)

    assert release.data["status"] == "REVIEW_REQUIRED"
    assert "Compare them against the baseline" in release.data["recommendation"]
