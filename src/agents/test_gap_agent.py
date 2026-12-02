"""
Test Gap and Generation Agent for ChangeEcho.

Purpose:
- Find missing regression tests and propose new targeted pytest cases.
- Reviews existing test suites against identified semantic risks and affected workflows.
- Detects untested boundary conditions, missing workflow integrations, and unverified edge cases.
- Proposes executable pytest test cases with inputs, expected outputs, and explainable reasoning.
- Supports developer approval workflows and sandbox test execution.
- Registers test gaps as empirical evidence in the Evidence Ledger.
"""
from __future__ import annotations

import ast
import json
import os
import re
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from src.agents.base import AgentResult, AgentState, AgentStatus, BaseAgent, EvidenceItem
from src.config import DEFAULT_CONFIG, ChangeEchoConfig
from src.test_runner import ExecutionSummary, TestRunner


@dataclass
class TestGapDetail:
    gap_id: str
    kind: str  # MISSING_BOUNDARY_TEST, MISSING_WORKFLOW_TEST, UNTESTED_GUARD_CONDITION, COUNTERFACTUAL_EDGE
    target_function: str
    target_workflow: Optional[str]
    description: str
    severity: str  # CRITICAL, HIGH, MEDIUM, LOW
    evidence_basis: str


@dataclass
class GeneratedTestCase:
    test_id: str
    test_name: str
    target_function: str
    category: str  # BOUNDARY_CHECK, WORKFLOW_INTEGRATION, GUARD_CONDITION, COUNTERFACTUAL
    code: str
    inputs: Dict[str, Any]
    expected_behavior: str
    reasoning: str
    status: str = "PROPOSED"  # PROPOSED, APPROVED, EXECUTED, REJECTED
    execution_result: Optional[Dict[str, Any]] = None


@dataclass
class TestGapAnalysisData:
    summary: str = ""
    total_gaps_identified: int = 0
    gaps: List[Dict[str, Any]] = field(default_factory=list)
    proposed_tests: List[Dict[str, Any]] = field(default_factory=list)
    evidence_ids: List[str] = field(default_factory=list)


class TestGapAgent(BaseAgent):
    """
    Worker Agent: Proactively discovers missing test coverage for high-risk changes
    and generates targeted pytest regression test cases.
    """

    def __init__(self, config: Optional[ChangeEchoConfig] = None):
        super().__init__(
            name="test_gap",
            description="Identifies untested boundary conditions and workflow gaps, synthesizing new pytest test cases."
        )
        self.config = config or DEFAULT_CONFIG
        self.client = None
        self._init_genai_client()

    def _init_genai_client(self) -> None:
        if os.environ.get("CHANGEECHO_OFFLINE", "").lower() in ("1", "true", "yes"):
            self.client = None
            return
        api_key = self.config.get_api_key()
        if api_key:
            try:
                from google import genai
                self.client = genai.Client(api_key=api_key)
            except Exception:
                self.client = None

    def run(self, state: AgentState) -> AgentResult:
        start_time = time.time()
        state.log_event(self.name, "Starting Test Gap and Generation analysis")

        # 1. Retrieve upstream findings from Change Understanding and Impact Investigation
        cu_res = state.agent_results.get("change_understanding")
        cu_data = cu_res.data if cu_res else {}

        impact_res = state.agent_results.get("impact_investigation")
        impact_data = impact_res.data if impact_res else {}

        # Discover existing test functions
        existing_test_names = self._discover_existing_test_names(state)

        # 2. Detect Gaps against Risks
        gaps: List[TestGapDetail] = []
        collected_evidence_ids: List[str] = []

        # Check for Boundary Gaps
        boundary_changes = cu_data.get("boundary_changes", [])
        if boundary_changes:
            for b in boundary_changes:
                gap = TestGapDetail(
                    gap_id=f"gap_boundary_{len(gaps) + 1:02d}",
                    kind="MISSING_BOUNDARY_TEST",
                    target_function=b.get("affected_boundary", "target_function"),
                    target_workflow="Eligibility & Decision Logic",
                    description=(
                        f"Boundary condition mutated ({b.get('operator_mutation')}). "
                        f"Requires exact-threshold test to detect boundary inversion."
                    ),
                    severity="CRITICAL",
                    evidence_basis=f"Syntactic operator mutation: {b.get('operator_mutation')}"
                )
                gaps.append(gap)

                ev = state.add_evidence(
                    source_type="TEST_GAP",
                    location=f"boundary:{b.get('operator_mutation')}",
                    snippet=f"Operator: {b.get('operator_mutation')} | Description: {b.get('description')}",
                    description=gap.description,
                    metadata={"severity": gap.severity, "kind": gap.kind},
                    prefix="ev_gap"
                )
                collected_evidence_ids.append(ev.id)

        # Check for Workflow Integration Gaps
        workflows = impact_data.get("workflow_impacts", [])
        for wf in workflows:
            wf_name = wf.get("workflow_name", "")
            # Check if any existing test covers this workflow
            matching_tests = [t for t in existing_test_names if any(w.lower() in t.lower() for w in wf_name.split())]
            if not matching_tests or wf.get("impact_level") == "HIGH":
                gap = TestGapDetail(
                    gap_id=f"gap_wf_{len(gaps) + 1:02d}",
                    kind="MISSING_WORKFLOW_TEST",
                    target_function=", ".join(wf.get("entry_functions", [])),
                    target_workflow=wf_name,
                    description=f"High-impact workflow '{wf_name}' requires end-to-end regression verification under modified rules.",
                    severity="HIGH" if wf.get("impact_level") == "HIGH" else "MEDIUM",
                    evidence_basis=f"Affected entry functions: {wf.get('entry_functions')}"
                )
                gaps.append(gap)

                ev = state.add_evidence(
                    source_type="TEST_GAP",
                    location=f"workflow:{wf_name}",
                    snippet=f"Workflow: {wf_name} | Impact: {wf.get('impact_level')}",
                    description=gap.description,
                    metadata={"severity": gap.severity, "kind": gap.kind},
                    prefix="ev_gap"
                )
                collected_evidence_ids.append(ev.id)

        # Check for Guard Condition Gaps
        cond_mutations = cu_data.get("condition_mutations", [])
        for c in cond_mutations:
            gap = TestGapDetail(
                gap_id=f"gap_cond_{len(gaps) + 1:02d}",
                kind="UNTESTED_GUARD_CONDITION",
                target_function=c.get("function_name", "target_function"),
                target_workflow="Guard & Validation Flow",
                description=f"Condition mutation ({c.get('kind')}): '{c.get('old_snippet')}'. Requires explicit negative test case.",
                severity="HIGH",
                evidence_basis=c.get("description", "")
            )
            gaps.append(gap)

        # 3. Generate Targeted PyTest Cases
        proposed_tests = self._synthesize_test_cases(
            gaps=gaps,
            cu_data=cu_data,
            impact_data=impact_data,
            state=state
        )

        for test in proposed_tests:
            ev = state.add_evidence(
                source_type="GENERATED_TEST",
                location=test.test_name,
                snippet=test.code,
                description=f"Proposed regression test for {test.target_function} ({test.category})",
                metadata={"test_id": test.test_id, "inputs": test.inputs, "expected": test.expected_behavior},
                prefix="ev_gen_test"
            )
            collected_evidence_ids.append(ev.id)

        summary_text = (
            f"Identified {len(gaps)} test gap(s) across boundary logic and affected workflows. "
            f"Generated {len(proposed_tests)} targeted pytest regression scenario(s) awaiting developer review."
        )

        data = TestGapAnalysisData(
            summary=summary_text,
            total_gaps_identified=len(gaps),
            gaps=[asdict(g) for g in gaps],
            proposed_tests=[asdict(t) for t in proposed_tests],
            evidence_ids=collected_evidence_ids
        )

        exec_time = (time.time() - start_time) * 1000
        state.log_event(
            self.name,
            "Test Gap analysis completed",
            {"gaps_found": len(gaps), "tests_generated": len(proposed_tests)}
        )

        return AgentResult(
            agent_name=self.name,
            status=AgentStatus.COMPLETED,
            summary=summary_text,
            data=asdict(data),
            evidence_ids=collected_evidence_ids,
            uncertainties=state.uncertainties,
            execution_time_ms=exec_time,
            source="GEMINI_API" if self.client else "OFFLINE_HEURISTIC"
        )

    # -------------------------------------------------------------------------
    # Test Generation Engine
    # -------------------------------------------------------------------------

    def _discover_existing_test_names(self, state: AgentState) -> List[str]:
        """Discovers existing test names from project test files."""
        root = Path(state.project_root) if state.project_root else Path.cwd()
        test_names = []
        for p in root.rglob("test_*.py"):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    tree = ast.parse(f.read(), filename=str(p))
                for node in ast.walk(tree):
                    if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                        test_names.append(node.name)
            except Exception:
                continue
        return test_names

    def _synthesize_test_cases(
        self,
        gaps: List[TestGapDetail],
        cu_data: Dict[str, Any],
        impact_data: Dict[str, Any],
        state: AgentState
    ) -> List[GeneratedTestCase]:
        """Generates executable pytest test cases addressing the identified gaps."""
        if self.client:
            try:
                return self._call_gemini_test_generation(gaps, cu_data, impact_data, state)
            except Exception:
                pass

        return self._heuristic_test_generation(gaps, cu_data, impact_data, state)

    def _call_gemini_test_generation(
        self,
        gaps: List[TestGapDetail],
        cu_data: Dict[str, Any],
        impact_data: Dict[str, Any],
        state: AgentState
    ) -> List[GeneratedTestCase]:
        prompt = f"""You are the Test Gap and Generation Agent for ChangeEcho.
Review the following code change risks and test gaps, then propose clean, executable pytest test cases.

CHANGE SUMMARY:
- Intended: {cu_data.get('intended_change')}
- Unintended Risk: {cu_data.get('unintended_risk')}
- Boundary Changes: {cu_data.get('boundary_changes')}
- Affected Workflows: {impact_data.get('workflow_impacts')}
- Identified Gaps: {[asdict(g) for g in gaps]}

INSTRUCTIONS:
Generate 2 to 3 targeted pytest test cases that directly probe the boundary condition or downstream workflows.
Make sure the tests import models and functions properly according to this project's structure:
`from examples.placement_portal.models import Student, Company`
`from examples.placement_portal.eligibility import is_eligible`
`from examples.placement_portal.workflows import submit_application, get_eligible_students`

Respond strictly with a JSON list of objects:
[
  {{
    "test_name": "test_...",
    "target_function": "...",
    "category": "BOUNDARY_CHECK|WORKFLOW_INTEGRATION|COUNTERFACTUAL",
    "inputs": {{"param": "val"}},
    "expected_behavior": "...",
    "reasoning": "...",
    "code": "def test_...():\\n    ..."
  }}
]
"""
        response = self.client.models.generate_content(
            model=self.config.gemini_model_name,
            contents=prompt
        )
        text = response.text.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\n", "", text)
            text = re.sub(r"\n```$", "", text)

        parsed = json.loads(text)
        tests = []
        for i, item in enumerate(parsed):
            tests.append(GeneratedTestCase(
                test_id=f"gen_test_{i + 1:02d}",
                test_name=item.get("test_name", f"test_generated_{i + 1}"),
                target_function=item.get("target_function", "is_eligible"),
                category=item.get("category", "BOUNDARY_CHECK"),
                code=item.get("code", ""),
                inputs=item.get("inputs", {}),
                expected_behavior=item.get("expected_behavior", ""),
                reasoning=item.get("reasoning", "")
            ))
        return tests

    def _heuristic_test_generation(
        self,
        gaps: List[TestGapDetail],
        cu_data: Dict[str, Any],
        impact_data: Dict[str, Any],
        state: AgentState
    ) -> List[GeneratedTestCase]:
        """High-precision offline generator producing clean, idiomatic pytest tests."""
        tests: List[GeneratedTestCase] = []

        # 1. Exact Boundary Test
        boundary_changes = cu_data.get("boundary_changes", [])
        if boundary_changes:
            b = boundary_changes[0]
            tests.append(GeneratedTestCase(
                test_id=f"gen_test_{len(tests) + 1:02d}",
                test_name="test_generated_exact_cutoff_boundary",
                target_function="is_eligible",
                category="BOUNDARY_CHECK",
                inputs={"student_cgpa": 7.5, "company_min_cgpa": 7.5},
                expected_behavior="Student with CGPA == 7.5 must evaluate to True under inclusive baseline specification.",
                reasoning=(
                    f"Direct verification of boundary mutation {b.get('operator_mutation')}. "
                    "Tests whether an input exactly matching the minimum requirement is correctly admitted."
                ),
                code="""def test_generated_exact_cutoff_boundary():
    \"\"\"Generated by ChangeEcho: Verifies inclusive threshold behavior.\"\"\"
    from examples.placement_portal.models import Student, Company
    from examples.placement_portal.eligibility import is_eligible

    company = Company(id="COMP_AI", name="AI Corp", min_cgpa=7.5)
    student = Student(id="STU_EXACT", name="Jordan", cgpa=7.5)
    
    # Under baseline specification, cgpa >= min_cgpa is True.
    assert is_eligible(student, company) is True
"""
            ))

            # 2. Counterfactual / Edge Delta Test (just below threshold)
            tests.append(GeneratedTestCase(
                test_id=f"gen_test_{len(tests) + 1:02d}",
                test_name="test_generated_near_boundary_exclusion",
                target_function="is_eligible",
                category="COUNTERFACTUAL",
                inputs={"student_cgpa": 7.49, "company_min_cgpa": 7.5},
                expected_behavior="Student with CGPA 7.49 must evaluate to False.",
                reasoning="Counterfactual probe verifying that precision boundary is preserved just below cutoff.",
                code="""def test_generated_near_boundary_exclusion():
    \"\"\"Generated by ChangeEcho: Counterfactual probe near threshold boundary.\"\"\"
    from examples.placement_portal.models import Student, Company
    from examples.placement_portal.eligibility import is_eligible

    company = Company(id="COMP_AI", name="AI Corp", min_cgpa=7.5)
    student = Student(id="STU_JUST_BELOW", name="Taylor", cgpa=7.49)
    
    assert is_eligible(student, company) is False
"""
            ))

        # 3. Downstream Workflow Integration Test
        workflows = impact_data.get("workflow_impacts", [])
        if workflows:
            wf = workflows[0]
            tests.append(GeneratedTestCase(
                test_id=f"gen_test_{len(tests) + 1:02d}",
                test_name="test_generated_workflow_application_boundary",
                target_function="submit_application",
                category="WORKFLOW_INTEGRATION",
                inputs={"workflow": wf.get("workflow_name"), "student_cgpa": 7.5},
                expected_behavior="Application submission must be ACCEPTED for exact threshold student.",
                reasoning=f"Verifies end-to-end impact on downstream workflow '{wf.get('workflow_name')}'.",
                code="""def test_generated_workflow_application_boundary():
    \"\"\"Generated by ChangeEcho: Verifies downstream workflow integration.\"\"\"
    from examples.placement_portal.models import Student, Company
    from examples.placement_portal.workflows import submit_application

    company = Company(id="COMP_AI", name="AI Corp", min_cgpa=7.5)
    student = Student(id="STU_WF_EXACT", name="Morgan", cgpa=7.5)
    
    app = submit_application(student, company)
    assert app.status == "ACCEPTED"
"""
            ))

        return tests

    # -------------------------------------------------------------------------
    # Sandboxed / Guarded Execution of Generated Tests
    # -------------------------------------------------------------------------

    def execute_test(self, test: GeneratedTestCase, repo_root: Optional[str] = None) -> Dict[str, Any]:
        """
        Executes a generated test case in an isolated temporary file via TestRunner.
        Returns execution outcome and identifies whether it detected a regression.
        """
        root = Path(repo_root) if repo_root else Path.cwd()
        runner = TestRunner(repo_root=str(root))

        header = "import pytest\n\n"
        with tempfile.TemporaryDirectory(prefix="changeecho-generated-tests-") as temp_dir:
            temp_test_file = Path(temp_dir) / f"test_{test.test_id}.py"
            temp_test_file.write_text(header + test.code, encoding="utf-8")
            res_item = runner._run_single_test(test.test_name, str(temp_test_file))

            outcome = {
                "test_id": test.test_id,
                "test_name": test.test_name,
                "status": res_item.status,
                "duration_seconds": res_item.duration_seconds,
                "error_message": res_item.error_message,
                "detected_regression": res_item.status == "FAILED"
            }
            test.status = "EXECUTED"
            test.execution_result = outcome
            return outcome
