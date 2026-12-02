"""Project intake, static analysis, and sandbox-gated test execution routes."""

import ast
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from dashboard import github_actions
from src.agents import AgentResult, AgentState, AgentStatus
from src.agents.change_understanding_agent import ChangeUnderstandingAgent
from src.agents.release_risk_agent import ReleaseRiskAgent
from src.agents.test_gap_agent import TestGapAgent
from src.agents.test_verification_agent import TestVerificationAgent
from src.change_analyzer import ChangeAnalyzer
from src.config import ChangeEchoConfig
from src.coverage_signal import changed_lines_from_diff, line_scores
from src.dependency_analyzer import DependencyAnalyzer
from src.llm_reasoner import LLMReasoner
from src.project_intake import IntakeError, ProjectContext, ProjectIntake
from src.test_selector import TestSelector


router = APIRouter()
project_intake = ProjectIntake()
logger = logging.getLogger(__name__)
MAX_ACTIVE_GITHUB_ACTION_JOBS = 4
GITHUB_ACTION_JOB_RETENTION_SECONDS = 1800
github_action_jobs: Dict[str, Dict] = {}
github_action_jobs_lock = threading.Lock()


def _refresh_verification_and_release(report: Dict):
    state = AgentState(
        project_root="",
        raw_diff=report.get("diff_text", ""),
    )
    state.agent_results["report_data"] = AgentResult(
        agent_name="report_data",
        status=AgentStatus.COMPLETED,
        summary="Dashboard analysis and sandbox evidence.",
        data=report,
    )
    verification = TestVerificationAgent().run(state)
    state.agent_results["test_verification"] = verification
    release_risk = ReleaseRiskAgent().run(state)
    report["test_verification"] = verification.data
    report["release_risk"] = release_risk.data


def _get_owned_context(session_id: str, user_id: str) -> ProjectContext:
    try:
        context = project_intake.get(session_id)
    except IntakeError as exc:
        raise HTTPException(status_code=404, detail="Analysis session not found.") from exc
    if context.owner_user_id != user_id:
        raise HTTPException(status_code=404, detail="Analysis session not found.")
    return context


def _update_github_action_job(job_id: str, **updates):
    with github_action_jobs_lock:
        job = github_action_jobs.get(job_id)
        if job is not None:
            job.update(updates)


def _purge_expired_github_action_jobs(now: float):
    expired = [
        job_id for job_id, job in github_action_jobs.items()
        if job["status"] in {"completed", "failed"}
        and now - job["created_at"] > GITHUB_ACTION_JOB_RETENTION_SECONDS
    ]
    for job_id in expired:
        github_action_jobs.pop(job_id, None)


def _run_github_action_job(job_id: str, context: ProjectContext, operation: str, payload: Dict):
    _update_github_action_job(job_id, status="running")
    try:
        action_result = github_actions.run_job(context, operation, payload)
        if action_result.get("status") != "completed":
            _update_github_action_job(
                job_id,
                status="failed",
                message=action_result.get("message", "The GitHub Actions runner could not complete the request."),
                github_actions_url=action_result.get("github_actions_url"),
            )
            return

        context.traces = action_result.get("traces", {})
        context.lines = action_result.get("lines", {})
        if context.latest_report is not None:
            for key, value in action_result.get("report", {}).items():
                context.latest_report[key] = value
            context.latest_report["traces"] = context.traces
            context.latest_report["trace_count"] = len(context.traces)
            candidate_tests = context.latest_report.get("candidate_tests", [])
            context.latest_report["coverage_signal"] = {
                "mode": "line" if context.lines else "function" if context.traces else "none",
                "tests_with_function_traces": len(context.traces),
                "tests_with_line_coverage": len(context.lines),
                "tests_total": len(candidate_tests),
            }
            warnings = [
                warning for warning in context.latest_report.get("warnings", [])
                if not warning.startswith((
                    "No execution traces are available yet.",
                    "Execution traces cover ",
                ))
            ]
            if not context.traces and candidate_tests:
                warnings.append(
                    "No execution traces are available yet. Run the prioritized tests in the isolated sandbox to collect traces."
                )
            elif context.traces and len(context.traces) < len(candidate_tests):
                warnings.append(
                    f"Execution traces cover {len(context.traces)} of {len(candidate_tests)} tests. "
                    "Use 'Collect coverage' once so every test can be scored by the code it actually runs."
                )
            context.latest_report["warnings"] = warnings
            _refresh_verification_and_release(context.latest_report)

        _update_github_action_job(
            job_id,
            status="completed",
            result=action_result.get("result"),
            github_actions_url=action_result.get("github_actions_url"),
        )
    except github_actions.GitHubActionsError as exc:
        _update_github_action_job(job_id, status="failed", message=str(exc))
    except Exception:
        logger.exception("Unexpected error while running GitHub Actions job %s", job_id)
        _update_github_action_job(
            job_id,
            status="failed",
            message="The GitHub Actions job failed unexpectedly. Check the Actions run for details.",
        )


def _queue_github_action_job(
    context: ProjectContext,
    operation: str,
    payload: Dict,
):
    if not github_actions.is_configured(context):
        raise HTTPException(
            status_code=503,
            detail="Hosted tests require a public GitHub project and CHANGEECHO_GITHUB_ACTIONS_TOKEN on the dashboard service.",
        )

    now = time.time()
    with github_action_jobs_lock:
        _purge_expired_github_action_jobs(now)

        active_count = sum(
            job["status"] in {"queued", "running"}
            for job in github_action_jobs.values()
        )
        if active_count >= MAX_ACTIVE_GITHUB_ACTION_JOBS:
            raise HTTPException(
                status_code=503,
                detail="The dashboard already has the maximum number of active GitHub Actions jobs. Try again shortly.",
            )

        job_id = uuid.uuid4().hex
        github_action_jobs[job_id] = {
            "job_id": job_id,
            "session_id": context.session_id,
            "owner_user_id": context.owner_user_id,
            "status": "queued",
            "created_at": now,
        }

    worker = threading.Thread(
        target=_run_github_action_job,
        args=(job_id, context, operation, payload),
        daemon=True,
    )
    worker.start()
    return JSONResponse(
        status_code=202,
        content={
            "job_id": job_id,
            "status": "queued",
            "message": "The public GitHub project was queued for isolated testing on GitHub Actions.",
        },
    )


class ZipIntakeRequest(BaseModel):
    project_zip_base64: str
    baseline_zip_base64: Optional[str] = None
    diff_text: Optional[str] = None
    project_name: Optional[str] = None
    budget: int = Field(default=5, ge=1, le=50)


class GitHubIntakeRequest(BaseModel):
    repository_url: str
    base_ref: str = "main"
    head_ref: str
    budget: int = Field(default=5, ge=1, le=50)


class ProjectAnalysisRequest(BaseModel):
    session_id: str
    budget: int = Field(default=5, ge=1, le=50)
    w_dep: float = Field(default=0.30, ge=0, le=1)
    w_trace: float = Field(default=0.35, ge=0, le=1)
    w_llm: float = Field(default=0.35, ge=0, le=1)


class ProjectRunTestsRequest(BaseModel):
    session_id: str
    test_names: List[str] = Field(default_factory=list, max_length=50)


class ProjectCompareTestsRequest(ProjectRunTestsRequest):
    pass


class ProjectSelectionBenchmarkRequest(BaseModel):
    session_id: str
    budget: int = Field(default=5, ge=1, le=50)


class TestProposalDecisionRequest(BaseModel):
    session_id: str
    proposal_id: str = Field(min_length=1, max_length=80)
    decision: Literal["APPROVED", "REJECTED"]


class RunTestProposalsRequest(BaseModel):
    session_id: str
    proposal_ids: List[str] = Field(min_length=1, max_length=10)


class CompareTestProposalsRequest(RunTestProposalsRequest):
    pass


class TestCollector(ast.NodeVisitor):
    def __init__(self, relative_path: str):
        self.relative_path = relative_path
        self.class_names: List[str] = []
        self.test_locations: Dict[str, str] = {}

    def visit_ClassDef(self, node):
        self.class_names.append(node.name)
        self.generic_visit(node)
        self.class_names.pop()

    def visit_FunctionDef(self, node):
        if node.name.startswith("test_"):
            parts = [self.relative_path, *self.class_names, node.name]
            node_id = "::".join(parts)
            self.test_locations[node_id] = node_id
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node):
        self.visit_FunctionDef(node)


COVERAGE_BATCH_SIZE = 100         # tests per container: keeps the docker command line well under Windows' 32k limit
MAX_COVERAGE_TESTS = 1000         # upper bound for one "collect coverage" request (10 containers)


def _clean_line_payload(raw) -> Dict[str, Dict[str, List[List[int]]]]:
    """Accept only {nodeid: {path: [[int, int], ...]}}; anything else from the container is dropped."""
    cleaned: Dict[str, Dict[str, List[List[int]]]] = {}
    if not isinstance(raw, dict):
        return cleaned
    for nodeid, per_file in raw.items():
        if not isinstance(nodeid, str) or not isinstance(per_file, dict):
            continue
        files: Dict[str, List[List[int]]] = {}
        for path, ranges in per_file.items():
            if not isinstance(path, str) or not isinstance(ranges, list):
                continue
            good = [
                [int(r[0]), int(r[1])]
                for r in ranges
                if isinstance(r, list) and len(r) == 2 and all(isinstance(n, int) and not isinstance(n, bool) for n in r)
            ]
            if good:
                files[path] = good
        cleaned[nodeid] = files
    return cleaned


def _extract_sandbox_metadata(output: str) -> Optional[Dict]:
    marker_prefix = "CHANGEECHO_RESULT="
    marker_index = output.find(marker_prefix)
    if marker_index < 0:
        return None
    marker = output[marker_index + len(marker_prefix):].splitlines()[0].strip()
    try:
        payload = json.loads(marker)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def discover_tests_and_syntax_issues(project_root: Path):
    tests: Dict[str, str] = {}
    syntax_issues: List[str] = []
    scanned = 0
    for path in project_root.rglob("*.py"):
        relative = path.relative_to(project_root)
        if any(part.startswith(".") or part in {".venv", "venv", "__pycache__", "node_modules"} for part in relative.parts):
            continue
        scanned += 1
        if scanned > 2000:
            syntax_issues.append("Python source scan stopped at the 2,000-file safety limit.")
            break
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(relative))
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            if isinstance(exc, SyntaxError):
                syntax_issues.append(f"Could not parse {relative}: line {exc.lineno or '?'}.")
            continue

        is_test_file = (
            path.name.startswith("test_")
            or path.name.endswith("_test.py")
            or "tests" in relative.parts
        )
        if is_test_file:
            collector = TestCollector(relative.as_posix())
            collector.visit(tree)
            tests.update(collector.test_locations)
    return tests, syntax_issues


def _build_project_comparison(
    context: ProjectContext,
    change_result,
    dependency_result,
    dependency_analyzer: DependencyAnalyzer,
    llm_result,
    affected_workflows: List[str],
    modified_functions: List[str],
):
    changed_files = [path for path in change_result.modified_files if path]
    impacted_files = []
    seen = set()
    for function_name, distance in dependency_result.affected_functions.items():
        if distance <= 0:
            continue
        node = dependency_analyzer.nodes.get(function_name)
        if not node:
            continue
        file_path = node.file_path
        if file_path not in seen and file_path not in changed_files:
            impacted_files.append(file_path)
            seen.add(file_path)
    impacted_files = sorted(dict.fromkeys(impacted_files))[:8]
    change_summary = llm_result.change_summary or "The modified logic changes how the project evaluates a decision or works through a downstream workflow."
    affected_summary = ", ".join(affected_workflows[:4]) if affected_workflows else "the surrounding workflow"
    baseline_name = context.baseline_name or "Baseline project"
    modified_name = context.project_name or "Modified project"
    sync_steps = []
    if changed_files:
        sync_steps.append(f"Keep the new logic in {changed_files[0]} so the modified project stays in sync with the intended change.")
    else:
        sync_steps.append("Keep the modified code path in the updated project so the project stays in sync while reviewing the downstream behavior it changes.")
    if affected_workflows:
        sync_steps.append(f"Review downstream callers such as {affected_summary} and make sure they still handle the new boundary or return values correctly.")
    if impacted_files:
        sync_steps.append(f"Update the related files most likely to be affected: {', '.join(impacted_files)}.")
    sync_steps.append("Add a regression test that preserves the intended change while covering the edge case or workflow it impacts.")
    explanation = (
        f"This comparison uses the {baseline_name} as the starting point and the {modified_name} as the updated version. "
        f"{change_summary} The changed behavior is likely to influence {affected_summary}. "
        f"To keep the modified project synchronized without losing the new change, keep the updated decision in the changed file, review each downstream caller that depends on it, and add a regression test that locks the intended behavior in place."
    )
    return {
        "baseline_name": baseline_name,
        "modified_name": modified_name,
        "changed_files": changed_files,
        "affected_files": impacted_files,
        "summary": change_summary,
        "sync_actions": sync_steps,
        "natural_language": explanation,
    }


def _build_impact_map(dependency_result, dependency_analyzer, modified_functions):
    """Builds a small caller-direction graph around the changed functions."""
    distances = dependency_result.affected_functions
    nodes_by_name = {}
    for function_name, distance in distances.items():
        node = dependency_analyzer.nodes.get(function_name)
        nodes_by_name[function_name] = {
            "name": function_name,
            "file": node.file_path if node else "",
            "distance": distance,
        }

    for function_name in modified_functions:
        if function_name not in nodes_by_name:
            nodes_by_name[function_name] = {
                "name": function_name,
                "file": "",
                "distance": 0,
            }

    caller_edges = sorted(
        {
            (callee, caller)
            for caller, callee in dependency_result.call_edges
            if callee in nodes_by_name
            and caller in nodes_by_name
            and nodes_by_name[caller]["distance"] == nodes_by_name[callee]["distance"] + 1
        }
    )
    caller_edges = [{"source": source, "target": target} for source, target in caller_edges]
    callers = {edge["source"] for edge in caller_edges}
    workflow_names = sorted({
        edge["target"] for edge in caller_edges if edge["target"] not in callers
    })

    visible_names = sorted(
        nodes_by_name,
        key=lambda name: (nodes_by_name[name]["distance"], name),
    )
    truncated = len(visible_names) > 60
    visible_names = visible_names[:60]
    visible = set(visible_names)
    edges = [
        edge for edge in caller_edges
        if edge["source"] in visible and edge["target"] in visible
    ]
    workflow_set = set(workflow_names)
    nodes = []
    for name in visible_names:
        node = nodes_by_name[name]
        role = (
            "modified" if node["distance"] == 0
            else "workflow" if name in workflow_set
            else "affected"
        )
        nodes.append({**node, "role": role})

    return {
        "nodes": nodes,
        "edges": edges,
        "workflow_names": workflow_names,
        "affected_function_count": len(distances),
        "truncated": truncated,
    }


def _build_risk_explanations(
    change_result,
    llm_result,
    impact_map,
    selected_tests,
):
    """Turns the available diff, call graph, and test ranking into review guidance."""
    modified = {}
    for item in change_result.modified_functions:
        modified.setdefault(item.function_name, item)

    workflows = impact_map["workflow_names"]
    hypotheses = llm_result.hypotheses
    reasons = [
        {
            "name": test["test_name"],
            "reason": test["rationale"],
        }
        for test in selected_tests[:3]
    ]
    if not reasons:
        reasons = [
            {"name": scenario, "reason": "Suggested test scenario; review and implement it before relying on it."}
            for scenario in llm_result.suggested_test_cases[:3]
        ]

    risks = []
    for function_name, item in modified.items():
        removed = [
            line[1:].strip()
            for line in item.diff_snippet.splitlines()
            if line.startswith("-") and not line.startswith("---")
        ]
        added = [
            line[1:].strip()
            for line in item.diff_snippet.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        ]
        if removed and added:
            what_changed = (
                f'The code in {function_name}() changed from "{removed[0][:120]}" '
                f'to "{added[0][:120]}".'
            )
        elif item.operator_mutation:
            what_changed = f"{function_name}() changed: {item.operator_mutation}."
        else:
            what_changed = f"Logic in {function_name}() changed."

        might_break = (
            llm_result.behavioral_impact
            or f"Callers of {function_name}() may receive a different result."
        )
        why = (
            hypotheses[0] if hypotheses
            else f"Dependent functions use the result of {function_name}() to make their own decisions."
        )
        risks.append({
            "function": function_name,
            "file": item.file_path,
            "what_changed": what_changed,
            "what_might_break": might_break,
            "why_it_could_break": why,
            "affected_workflows": workflows,
            "tests_to_run": reasons,
        })
    return risks


def _get_test_function(tree: ast.AST, function_name: str):
    return next(
        (
            node for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == function_name
        ),
        None,
    )


def _literal_expression(expression: str):
    try:
        node = ast.parse(expression, mode="eval").body
        return ast.literal_eval(node)
    except (SyntaxError, ValueError, TypeError):
        return None


def _proposal(
    test_id: str,
    test_name: str,
    target_function: str,
    category: str,
    code: str,
    inputs: Dict,
    expected_behavior: str,
    reasoning: str,
):
    return {
        "test_id": test_id,
        "test_name": test_name,
        "target_function": target_function,
        "category": category,
        "code": code,
        "inputs": inputs,
        "expected_behavior": expected_behavior,
        "reasoning": reasoning,
        "status": "PROPOSED",
        "execution_result": None,
    }


def _module_import_name(module_path: Path, project_root: Path) -> str:
    parts = module_path.relative_to(project_root).with_suffix("").parts
    return ".".join(parts)


def _boundary_test_proposal(
    module_path: Path,
    import_name: str,
    changed_function: str,
    old_operator: str,
    new_operator: str,
    test_index: int,
):
    """Build an exact-value test for a supported scalar comparison."""
    try:
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, SyntaxError):
        return None

    function = _get_test_function(tree, changed_function)
    if function is None or function.args.posonlyargs or function.args.vararg or function.args.kwonlyargs or function.args.kwarg:
        return None

    operator_names = {
        ast.Gt: ">",
        ast.GtE: ">=",
        ast.Lt: "<",
        ast.LtE: "<=",
        ast.Eq: "==",
        ast.NotEq: "!=",
    }
    comparison = next(
        (
            node for node in ast.walk(function)
            if isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and len(node.comparators) == 1
            and operator_names.get(type(node.ops[0])) == new_operator
        ),
        None,
    )
    if comparison is None:
        return None

    def operand_details(node):
        if isinstance(node, ast.Name):
            return node.id, None, "scalar"
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return "", node.value, "constant"
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            return node.value.id, node.attr, "attribute"
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            return node.value.id, node.slice.value, "mapping"
        return None

    left = operand_details(comparison.left)
    right = operand_details(comparison.comparators[0])
    if left is None or right is None or (left[0] and left[0] == right[0]):
        return None

    function_args = function.args.args
    operand_names = {name for name in (left[0], right[0]) if name}
    if not operand_names or any(argument.arg not in operand_names for argument in function_args):
        return None
    required_args = [
        argument.arg
        for argument in function_args[:len(function_args) - len(function.args.defaults)]
    ]
    if any(argument not in {left[0], right[0]} for argument in required_args):
        return None

    expected = old_operator in {">=", "<=", "=="}
    inputs = {}
    setup_lines = []
    for operand in (left, right):
        argument_name, field_name, access_kind = operand
        if access_kind == "constant":
            continue
        if access_kind == "scalar":
            inputs[argument_name] = 7.5
            setup_lines.append(f"    {argument_name} = 7.5")
        else:
            inputs[f"{argument_name}_{field_name}"] = 7.5
            if access_kind == "mapping":
                setup_lines.append(f"    {argument_name} = {{{field_name!r}: 7.5}}")
            else:
                setup_lines.append(f"    {argument_name} = SimpleNamespace({field_name}=7.5)")

    call_args = [
        f"{argument.arg}={argument.arg}" if argument.arg in {left[0], right[0]} else None
        for argument in function_args
    ]
    if any(argument is None for argument in call_args):
        return None
    import_lines = [f"    from {import_name} import {changed_function}"]
    if left[2] == "attribute" or right[2] == "attribute":
        import_lines.insert(0, "    from types import SimpleNamespace")
    test_name = (
        "test_generated_exact_cutoff_boundary"
        if test_index == 1
        else f"test_generated_boundary_{test_index:02d}"
    )
    code = "\n".join([
        f"def {test_name}():",
        '    """Generated regression test for the changed comparison boundary."""',
        *import_lines,
        *setup_lines,
        f"    assert {changed_function}({', '.join(call_args)}) is {expected}",
    ])
    return _proposal(
        test_id=f"gen_test_{test_index:02d}",
        test_name=test_name,
        target_function=changed_function,
        category="BOUNDARY_CHECK",
        code=code,
        inputs=inputs,
        expected_behavior=f"Equal comparison operands evaluate to {expected} under the original {old_operator} operator.",
        reasoning=f"The change replaced {old_operator} with {new_operator}; equality directly exercises the altered boundary.",
    )


def _return_value_test_proposal(
    module_path: Path,
    import_name: str,
    function_name: str,
    old_return: str,
    test_index: int,
):
    expected = _literal_expression(old_return.removeprefix("return ").strip())
    if expected is None:
        return None
    try:
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, SyntaxError):
        return None
    function = _get_test_function(tree, function_name)
    if function is None or function.args.args or function.args.posonlyargs or function.args.kwonlyargs:
        return None
    test_name = f"test_generated_return_contract_{test_index:02d}"
    code = "\n".join([
        f"def {test_name}():",
        '    """Generated regression test for the prior literal return contract."""',
        f"    from {import_name} import {function_name}",
        f"    assert {function_name}() == {expected!r}",
    ])
    return _proposal(
        f"gen_test_{test_index:02d}",
        test_name,
        function_name,
        "RETURN_CONTRACT",
        code,
        {},
        f"{function_name}() returns {expected!r} as it did before the change.",
        f"The return changed from {old_return}; this checks the prior literal return behavior.",
    )


def _deleted_guard_test_proposal(
    module_path: Path,
    import_name: str,
    function_name: str,
    condition: str,
    return_expression: str,
    test_index: int,
):
    expected = _literal_expression(return_expression.removeprefix("return ").strip())
    if expected is None:
        return None
    if not condition.startswith("if "):
        return None
    try:
        condition_expression = condition.removeprefix("if ").rstrip(":")
        condition_node = ast.parse(f"if {condition_expression}:\n    pass").body[0].test
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
    except (SyntaxError, OSError, UnicodeDecodeError):
        return None
    function = _get_test_function(tree, function_name)
    if function is None or len(function.args.args) != 1 or function.args.posonlyargs or function.args.kwonlyargs:
        return None
    argument_name = function.args.args[0].arg
    negated = isinstance(condition_node, ast.UnaryOp) and isinstance(condition_node.op, ast.Not)
    predicate = condition_node.operand if negated else condition_node
    desired_truth = not negated

    if isinstance(predicate, ast.Attribute) and isinstance(predicate.value, ast.Name):
        receiver, field_name, kind = predicate.value.id, predicate.attr, "attribute"
    elif (
        isinstance(predicate, ast.Subscript)
        and isinstance(predicate.value, ast.Name)
        and isinstance(predicate.slice, ast.Constant)
        and isinstance(predicate.slice.value, str)
    ):
        receiver, field_name, kind = predicate.value.id, predicate.slice.value, "mapping"
    else:
        return None
    if receiver != argument_name:
        return None

    test_name = f"test_generated_deleted_guard_{test_index:02d}"
    setup = (
        f"    {argument_name} = {{{field_name!r}: {desired_truth!r}}}"
        if kind == "mapping"
        else f"    {argument_name} = SimpleNamespace({field_name}={desired_truth!r})"
    )
    lines = [
        f"def {test_name}():",
        '    """Generated regression test for a removed guard clause."""',
    ]
    if kind == "attribute":
        lines.append("    from types import SimpleNamespace")
    lines.extend([
        f"    from {import_name} import {function_name}",
        setup,
        f"    assert {function_name}({argument_name}) == {expected!r}",
    ])
    return _proposal(
        f"gen_test_{test_index:02d}",
        test_name,
        function_name,
        "GUARD_CONDITION",
        "\n".join(lines),
        {f"{argument_name}_{field_name}": desired_truth},
        f"When {condition}, {function_name} returns {expected!r} under the original guard.",
        "The guard clause was deleted; this exercises its trigger value and checks the previous early-return behavior.",
    )


def _removed_guard_return(diff_text: str, condition: str):
    lines = diff_text.splitlines()
    for index, line in enumerate(lines):
        if not line.startswith("-") or line.startswith("---"):
            continue
        if line[1:].strip() != condition:
            continue
        for candidate in lines[index + 1:]:
            if candidate.startswith("@@") or candidate.startswith("diff --git"):
                break
            if candidate.startswith("-") and not candidate.startswith("---"):
                removed_code = candidate[1:].strip()
                if removed_code:
                    return removed_code if removed_code.startswith("return ") else None
            elif candidate.startswith("+") and not candidate.startswith("+++"):
                continue
            elif candidate.strip():
                break
    return None


def _modified_guard_return(module_path: Path, function_name: str, condition: str):
    if not condition.startswith("if "):
        return None
    try:
        expected_test = ast.parse(
            f"if {condition.removeprefix('if ').rstrip(':')}:\n    pass"
        ).body[0].test
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
    except (SyntaxError, OSError, UnicodeDecodeError):
        return None
    function = _get_test_function(tree, function_name)
    if function is None:
        return None
    for node in ast.walk(function):
        if not isinstance(node, ast.If) or ast.dump(node.test) != ast.dump(expected_test):
            continue
        if not node.body or not isinstance(node.body[0], ast.Return) or node.body[0].value is None:
            return None
        try:
            value = ast.literal_eval(node.body[0].value)
        except (ValueError, TypeError):
            return None
        return f"return {value!r}"
    return None


def _generate_test_proposals(context: ProjectContext, change_result, impact_map):
    """Generate executable drafts only for changes with concrete, inferable examples."""
    changed_paths = {
        Path(path.replace("\\", "/")).as_posix().lstrip("./")
        for path in change_result.modified_files
    }
    state = AgentState(project_root=str(context.project_root), raw_diff=context.diff_text)
    understanding_agent = ChangeUnderstandingAgent()
    understanding_agent.client = None
    understanding = understanding_agent.run(state)
    changed_modules = {}
    for relative_path in changed_paths:
        if not relative_path.endswith(".py"):
            continue
        module_path = context.project_root / relative_path
        if module_path.is_file():
            changed_modules[relative_path] = module_path

    proposals = []
    seen_tests = set()
    for function in change_result.modified_functions:
        normalized_file = Path(function.file_path.replace("\\", "/")).as_posix().lstrip("./")
        module_path = changed_modules.get(normalized_file)
        if module_path is None:
            module_path = next(
                (path for relative, path in changed_modules.items() if normalized_file.endswith(relative)),
                None,
            )
        if module_path is None:
            continue
        import_name = _module_import_name(module_path, context.project_root)
        function_name = function.function_name
        for boundary in understanding.data.get("boundary_changes", []):
            old_operator = boundary["old_operator"]
            new_operator = boundary["new_operator"]
            if (old_operator, new_operator) not in {
                (">=", ">"), (">", ">="), ("<=", "<"), ("<", "<="), ("==", "!="), ("!=", "=="),
            }:
                continue
            proposal = _boundary_test_proposal(
                module_path,
                import_name,
                function_name,
                old_operator,
                new_operator,
                len(proposals) + 1,
            )
            if proposal and proposal["test_name"] not in seen_tests:
                proposals.append(proposal)
                seen_tests.add(proposal["test_name"])

        for mutation in understanding.data.get("return_mutations", []):
            if mutation["function_name"] != function_name:
                continue
            proposal = _return_value_test_proposal(
                module_path,
                import_name,
                function_name,
                mutation["old_return"],
                len(proposals) + 1,
            )
            if proposal and proposal["test_name"] not in seen_tests:
                proposals.append(proposal)
                seen_tests.add(proposal["test_name"])

        guard_mutations = [
            mutation
            for mutation in understanding.data.get("condition_mutations", [])
            if mutation["function_name"] == function_name
            and mutation["kind"] in {"DELETED_CONDITION", "MODIFIED_CONDITION"}
        ]
        for condition in guard_mutations:
            old_return = (
                _removed_guard_return(context.diff_text, condition["old_snippet"])
                if condition["kind"] == "DELETED_CONDITION"
                else _modified_guard_return(module_path, function_name, condition["new_snippet"])
            )
            if old_return is None:
                continue
            proposal = _deleted_guard_test_proposal(
                module_path,
                import_name,
                function_name,
                condition["old_snippet"],
                old_return,
                len(proposals) + 1,
            )
            if proposal and proposal["test_name"] not in seen_tests:
                proposals.append(proposal)
                seen_tests.add(proposal["test_name"])
    if proposals:
        return proposals

    # Preserve the original benchmark generator for its supported data-model layout.
    eligibility_module = next(
        (path for relative, path in changed_modules.items() if Path(relative).name == "eligibility.py"),
        None,
    )
    if eligibility_module is None or not all(
        (eligibility_module.parent / name).is_file() for name in ("models.py", "workflows.py")
    ):
        return []
    module_prefix = ".".join(eligibility_module.parent.relative_to(context.project_root).parts)
    if not module_prefix:
        module_prefix = eligibility_module.parent.name
    state.agent_results[understanding.agent_name] = understanding
    state.agent_results["impact_investigation"] = AgentResult(
        agent_name="impact_investigation",
        status=AgentStatus.COMPLETED,
        summary="Dashboard call-graph analysis",
        data={
            "workflow_impacts": [
                {
                    "workflow_name": node["name"],
                    "impact_level": "HIGH" if node["distance"] == 1 else "MEDIUM",
                    "entry_functions": [node["name"]],
                }
                for node in impact_map["nodes"]
                if node["distance"] > 0
            ],
        },
    )
    gap_agent = TestGapAgent()
    gap_agent.client = None
    result = gap_agent.run(state)
    proposals = result.data["proposed_tests"]
    for proposal in proposals:
        proposal["code"] = proposal["code"].replace(
            "examples.placement_portal",
            module_prefix,
        )
    return proposals


def analyze_project(
    context: ProjectContext,
    budget: int = 5,
    w_dep: float = 0.30,
    w_trace: float = 0.35,
    w_llm: float = 0.35,
):
    root = context.project_root
    change_analyzer = ChangeAnalyzer(repo_root=str(root))
    change_result = change_analyzer.parse_diff(context.diff_text)
    modified_functions = list(dict.fromkeys(item.function_name for item in change_result.modified_functions))
    dependency_analyzer = DependencyAnalyzer(root_dir=str(root))
    dependency_analyzer.build_call_graph()
    dependency_result = dependency_analyzer.compute_impact(modified_functions)
    affected_workflows = sorted(
        name for name, distance in dependency_result.affected_functions.items() if distance > 0
    )
    tests, syntax_issues = discover_tests_and_syntax_issues(root)
    context.test_locations = tests
    candidate_tests = list(tests)
    llm_result = LLMReasoner().reason_about_change(
        diff_text=context.diff_text,
        modified_functions=modified_functions,
        affected_workflows=affected_workflows,
        candidate_tests=candidate_tests,
    )

    dependency_scores = {name: 0.0 for name in candidate_tests}
    trace_scores = {name: 0.0 for name in candidate_tests}
    for test_name, calls in context.traces.items():
        if test_name not in tests:
            continue
        dependency_scores[test_name] = max(
            (dependency_result.dependency_scores.get(function, 0.0) for function in calls),
            default=0.0,
        )
        trace_scores[test_name] = max(
            (
                round(1.0 / (1.0 + 0.8 * dependency_result.affected_functions[function]), 3)
                for function in calls
                if function in dependency_result.affected_functions
            ),
            default=0.0,
        )

    # Line-level refinement: did the test execute the exact lines the diff touches?
    # (Coverage was recorded on the modified tree, so compare against new-side line numbers.)
    coverage_mode = "function" if context.traces else "none"
    covered_tests = [name for name in candidate_tests if name in context.lines]
    if covered_tests:
        changed_lines = changed_lines_from_diff(context.diff_text, side="new")
        trace_scores.update(line_scores(context.lines, changed_lines, covered_tests, trace_scores))
        coverage_mode = "line"

    selector = TestSelector(
        config=ChangeEchoConfig(
            weight_dependency=w_dep,
            weight_trace=w_trace,
            weight_llm=w_llm,
            max_test_suite_size=budget,
        )
    )
    selection = selector.fuse_and_select(
        candidate_tests,
        dependency_scores,
        trace_scores,
        llm_result.test_semantic_scores,
        budget_limit=budget,
    )

    comparison_report = _build_project_comparison(
        context,
        change_result,
        dependency_result,
        dependency_analyzer,
        llm_result,
        affected_workflows,
        modified_functions,
    )
    impact_map = _build_impact_map(
        dependency_result,
        dependency_analyzer,
        modified_functions,
    )
    proposed_tests = _generate_test_proposals(context, change_result, impact_map)
    previous_proposals = {
        item.get("test_id"): item
        for item in (context.latest_report or {}).get("proposed_tests", [])
    }
    for proposal in proposed_tests:
        previous = previous_proposals.get(proposal["test_id"])
        if previous and previous.get("code") == proposal["code"]:
            proposal["status"] = previous.get("status", proposal["status"])
            proposal["execution_result"] = previous.get("execution_result")
            proposal["comparison_result"] = previous.get("comparison_result")

    warnings = list(context.warnings) + syntax_issues
    changed_non_python = [path for path in change_result.modified_files if not path.endswith(".py")]
    if changed_non_python:
        warnings.append("Some changed files are outside the current Python AST analysis: " + ", ".join(changed_non_python[:8]))
    if not change_result.modified_files:
        warnings.append("No changed files were parsed. Confirm the supplied diff uses standard unified Git format and paths.")
    elif not modified_functions:
        warnings.append("No changed Python function could be mapped from the diff; dependency impact may be incomplete.")
    if not candidate_tests:
        warnings.append("No existing Python tests were discovered. Suggested scenarios below are drafts and were not executed.")
    if not context.traces and candidate_tests:
        warnings.append("No execution traces are available yet. Run the prioritized tests in the isolated sandbox to collect traces.")
    if candidate_tests and context.traces and len(context.traces) < len(candidate_tests):
        warnings.append(
            f"Execution traces cover {len(context.traces)} of {len(candidate_tests)} tests. "
            "Use 'Collect coverage' once so every test can be scored by the code it actually runs."
        )
    sandbox_image = "" if os.environ.get("RENDER") else os.environ.get("CHANGEECHO_SANDBOX_IMAGE", "")
    if not sandbox_image and not github_actions.is_configured(context):
        warnings.append(
            "Test execution is disabled until a trusted Docker image or GitHub Actions token for a public repository is configured."
        )
    if llm_result.source != "GEMINI_API":
        warnings.append("AI analysis is using the offline heuristic; semantic findings may be less complete than an LLM review.")

    selected_tests = [
        {
            "rank": item.rank,
            "test_name": item.test_name,
            "total_score": item.total_score,
            "score_dep": item.score_dep,
            "score_trace": item.score_trace,
            "score_llm": item.score_llm,
            "rationale": item.selection_rationale,
        }
        for item in selection.selected_tests
    ]
    risk_explanations = _build_risk_explanations(
        change_result,
        llm_result,
        impact_map,
        selected_tests,
    )
    report = {
        "session_id": context.session_id,
        "project_name": context.project_name,
        "source": context.source,
        "analysis_status": "partial" if warnings else "ready",
        "diff_text": context.diff_text,
        "changed_files": change_result.modified_files,
        "modified_functions": [
            {"name": item.function_name, "file": item.file_path}
            for item in change_result.modified_functions
        ],
        "affected_workflows": affected_workflows,
        "tests_found": len(candidate_tests),
        "candidate_tests": candidate_tests,
        "selection_scores": {
            "dependency": dependency_scores,
            "trace": trace_scores,
            "semantic": llm_result.test_semantic_scores,
        },
        "selection_weights": {
            "dependency": w_dep,
            "trace": w_trace,
            "semantic": w_llm,
        },
        "selected_tests": selected_tests,
        "proposed_tests": proposed_tests,
        "test_execution": (context.latest_report or {}).get("test_execution"),
        "test_comparison": (context.latest_report or {}).get("test_comparison"),
        "selection_benchmark": None,
        "proposal_execution": (context.latest_report or {}).get("proposal_execution"),
        "proposal_comparison": (context.latest_report or {}).get("proposal_comparison"),
        "trace_count": len(context.traces),
        "traces": context.traces,
        "coverage_signal": {
            "mode": coverage_mode,
            "tests_with_function_traces": len(context.traces),
            "tests_with_line_coverage": len(covered_tests),
            "tests_total": len(candidate_tests),
        },
        "dependency_graph": {
            "function_count": len(dependency_result.all_nodes),
            "edge_count": len(dependency_result.call_edges),
            "affected_functions": dependency_result.affected_functions,
            "impact_map": impact_map,
        },
        "risks": risk_explanations,
        "llm_reasoning": {
            "source": llm_result.source,
            "summary": llm_result.change_summary,
            "behavioral_impact": llm_result.behavioral_impact,
            "hypotheses": llm_result.hypotheses,
            "suggested_test_cases": llm_result.suggested_test_cases,
            "is_boundary_regression": llm_result.is_boundary_regression,
        },
        "project_comparison": comparison_report,
        "warnings": warnings,
        "sandbox_configured": bool(sandbox_image) or github_actions.is_configured(context),
        "execution_backend": (
            "github-actions" if github_actions.is_configured(context)
            else "docker" if sandbox_image
            else "unavailable"
        ),
        "sandbox_image": sandbox_image,
        "baseline_available": context.baseline_root is not None,
    }
    _refresh_verification_and_release(report)
    context.latest_report = report
    return report


@router.post("/api/intake/zip")
def intake_zip(request: ZipIntakeRequest, http_request: Request):
    try:
        context = project_intake.from_zips(
            request.project_zip_base64,
            request.baseline_zip_base64,
            request.diff_text,
        )
        context.owner_user_id = http_request.state.user["user_id"]
        if request.project_name and request.project_name.strip():
            context.project_name = request.project_name.strip()[:120]
        return analyze_project(context, budget=request.budget)
    except IntakeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/intake/github")
def intake_github(request: GitHubIntakeRequest, http_request: Request):
    try:
        context = project_intake.from_github(request.repository_url, request.base_ref, request.head_ref)
        context.owner_user_id = http_request.state.user["user_id"]
        return analyze_project(context, budget=request.budget)
    except IntakeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/project/report/{session_id}")
def get_project_report(session_id: str, request: Request):
    context = _get_owned_context(session_id, request.state.user["user_id"])
    if context.latest_report is None:
        raise HTTPException(status_code=404, detail="No analysis report is available for this session.")
    return context.latest_report


@router.get("/api/project/actions-jobs/{job_id}")
def get_github_action_job(job_id: str, http_request: Request):
    user_id = http_request.state.user["user_id"]
    with github_action_jobs_lock:
        _purge_expired_github_action_jobs(time.time())
        job = github_action_jobs.get(job_id)
        if job is None or job["owner_user_id"] != user_id:
            raise HTTPException(status_code=404, detail="GitHub Actions job not found.")
        return {
            key: job[key]
            for key in ("job_id", "status", "message", "result", "github_actions_url")
            if key in job
        }


@router.post("/api/project/analyze")
def reanalyze_project(request: ProjectAnalysisRequest, http_request: Request):
    try:
        context = _get_owned_context(request.session_id, http_request.state.user["user_id"])
        return analyze_project(context, request.budget, request.w_dep, request.w_trace, request.w_llm)
    except IntakeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _run_sandboxed_tests(
    context: ProjectContext,
    selected_tests: List[str],
    project_root: Optional[Path] = None,
    available_tests: Optional[Dict[str, str]] = None,
    persist_traces: bool = True,
    container_suffix: str = "",
):
    if os.environ.get("RENDER"):
        if context.source != "Public GitHub repository":
            message = "Render only runs public GitHub projects through GitHub Actions; ZIP uploads are not executed on the hosted service."
        else:
            message = "Hosted testing is unavailable until the GitHub Actions token is configured; tests were not run on Render."
        return {"status": "unavailable", "message": message}
    root = (project_root or context.project_root).resolve()
    allowed_roots = {context.project_root.resolve()}
    if context.baseline_root:
        allowed_roots.add(context.baseline_root.resolve())
    if root not in allowed_roots:
        return {"status": "invalid_project", "message": "The requested project tree is not part of this analysis session."}

    image = os.environ.get("CHANGEECHO_SANDBOX_IMAGE", "")
    if not image:
        return {
            "status": "unavailable",
            "message": "Uploaded code was not run on the host. Set CHANGEECHO_SANDBOX_IMAGE to a prebuilt trusted image with pytest and project dependencies.",
        }
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./:_@-]{0,254}", image):
        return {"status": "unavailable", "message": "CHANGEECHO_SANDBOX_IMAGE is not a valid local image reference."}
    docker = shutil.which("docker")
    if not docker:
        return {"status": "unavailable", "message": "Docker is not installed; uploaded code was not run on the host."}
    if not selected_tests:
        return {"status": "no_tests", "message": "There are no existing tests to execute. Suggested scenarios are review-only drafts."}
    test_locations = available_tests if available_tests is not None else context.test_locations
    valid_tests = [name for name in selected_tests if name in test_locations]
    if len(valid_tests) != len(selected_tests):
        return {"status": "invalid_selection", "message": "The request included test names not discovered in this project."}
    try:
        daemon = subprocess.run(
            [docker, "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "status": "unavailable",
            "message": "The Docker CLI check timed out after 15 seconds. Confirm the Docker engine is ready and that this dashboard process uses the same Docker context as your terminal; uploaded code was not run on the host.",
        }
    except OSError as exc:
        return {
            "status": "unavailable",
            "message": f"Could not run the Docker CLI: {exc}. Uploaded code was not run on the host.",
        }
    if daemon.returncode != 0:
        detail = (daemon.stderr or daemon.stdout).strip()
        if not detail:
            detail = "Docker returned no diagnostic output."
        return {
            "status": "unavailable",
            "message": f"Docker daemon check failed (exit code {daemon.returncode}): {detail[:1000]} Uploaded code was not run on the host.",
        }

    plugin = Path(__file__).resolve().parents[1] / "src" / "sandbox_pytest_plugin.py"
    suffix = f"-{container_suffix}" if container_suffix else ""
    container_name = "changeecho-" + context.session_id[:12] + suffix
    project_mount = f"type=bind,source={root},target=/workspace,readonly"
    plugin_mount = f"type=bind,source={plugin.parent.resolve()},target=/opt/changeecho,readonly"
    command = [
        docker, "run", "--rm", "--pull=never", "--name", container_name,
        "--network=none", "--memory=512m", "--cpus=1", "--pids-limit=96",
        "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--tmpfs=/tmp:rw,noexec,nosuid,size=64m,uid=65534,gid=65534",
        "--user=65534:65534", "--mount", project_mount, "--mount", plugin_mount,
        "--workdir=/workspace", "--env", "PYTHONPATH=/opt/changeecho",
        "--env", "PYTHONDONTWRITEBYTECODE=1", image,
        "python", "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider",
        "-p", "sandbox_pytest_plugin", *valid_tests,
    ]
    started = time.monotonic()
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        return {"status": "error", "message": f"Could not start the Docker sandbox: {exc}"}

    output_prefix: List[str] = []
    output_tail = [""]
    output_size = [0]
    truncated = [False]
    marker_prefix = "CHANGEECHO_RESULT="
    marker_line = [""]
    pending = [""]

    def note_marker(text: str):
        index = text.find(marker_prefix)
        if index >= 0:
            marker_line[0] = text[index:]

    def capture_output():
        for chunk in iter(lambda: process.stdout.read(4096), ""):
            # The shown output keeps only the first/last few KB, so remember the full result line
            # (it carries traces and executed lines and can be much larger than that window).
            pending[0] += chunk
            while "\n" in pending[0]:
                complete, pending[0] = pending[0].split("\n", 1)
                note_marker(complete)
            if len(pending[0]) > 8_000_000:
                pending[0] = ""
            output_size[0] += len(chunk)
            if not truncated[0] and output_size[0] <= 12000:
                output_prefix.append(chunk)
            elif not truncated[0]:
                combined = "".join(output_prefix) + chunk
                output_prefix[:] = [combined[:6000]]
                output_tail[0] = combined[-6000:]
                truncated[0] = True
            else:
                output_tail[0] = (output_tail[0] + chunk)[-6000:]

    output_thread = threading.Thread(target=capture_output, daemon=True)
    output_thread.start()
    try:
        return_code = process.wait(timeout=120)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
        subprocess.run([docker, "kill", container_name], capture_output=True, timeout=5, check=False)
        output_thread.join(timeout=5)
        return {"status": "timeout", "message": "Sandbox test run exceeded 120 seconds and was stopped."}
    output_thread.join(timeout=5)
    note_marker(pending[0])

    prefix_text = "".join(output_prefix)
    output = prefix_text + ("\n...[output truncated]...\n" + output_tail[0] if truncated[0] else "")
    payload = _extract_sandbox_metadata(marker_line[0] or output)
    if payload is not None:
        traces = payload.get("traces", {})
        traces = traces if isinstance(traces, dict) else {}
        if persist_traces:
            # Merge so that running a subset later does not discard what earlier runs learned.
            context.traces.update(traces)
            context.lines.update(_clean_line_payload(payload.get("lines")))
        results = payload.get("results", {})
        results = results if isinstance(results, dict) else {}
        if persist_traces and context.latest_report is not None:
            context.latest_report["trace_count"] = len(context.traces)
            context.latest_report["traces"] = context.traces
    else:
        results = {}
    counts = {
        "passed": sum(status == "PASSED" for status in results.values()),
        "failed": sum(status == "FAILED" for status in results.values()),
        "skipped": sum(status == "SKIPPED" for status in results.values()),
    }
    counts["not_reported"] = max(0, len(valid_tests) - sum(counts.values()))
    return {
        "status": "completed" if return_code == 0 else "failed",
        "duration_seconds": round(time.monotonic() - started, 2),
        "results": results,
        "counts": counts,
        "test_count": len(valid_tests),
        "traces": traces if payload is not None else (context.traces if persist_traces else {}),
        "output": output[-12000:],
        "message": "Tests ran inside the network-disabled Docker sandbox." if payload is not None else "Pytest did not return valid trace metadata; inspect the captured output.",
    }


@router.post("/api/project/run-tests")
def run_project_tests(request: ProjectRunTestsRequest, http_request: Request):
    try:
        context = _get_owned_context(request.session_id, http_request.state.user["user_id"])
    except IntakeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if github_actions.is_configured(context):
        return _queue_github_action_job(
            context,
            "run-tests",
            {"test_names": request.test_names},
        )
    result = _run_sandboxed_tests(context, request.test_names)
    if context.latest_report is not None and result["status"] in {"completed", "failed"}:
        context.latest_report["test_execution"] = {
            key: result[key]
            for key in ("status", "results", "counts", "duration_seconds", "message")
            if key in result
        }
        _refresh_verification_and_release(context.latest_report)
    return result


class ProjectSessionRequest(BaseModel):
    session_id: str


@router.post("/api/project/collect-coverage")
def collect_project_coverage(request: ProjectSessionRequest, http_request: Request):
    """Run the discovered suite once in the sandbox to record per-test function and line coverage."""
    try:
        context = _get_owned_context(request.session_id, http_request.state.user["user_id"])
    except IntakeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    names = sorted(context.test_locations)
    if not names:
        raise HTTPException(status_code=400, detail="No existing Python tests were discovered in this project.")
    selected = names[:MAX_COVERAGE_TESTS]
    batches = [selected[i:i + COVERAGE_BATCH_SIZE] for i in range(0, len(selected), COVERAGE_BATCH_SIZE)]
    if github_actions.is_configured(context):
        return _queue_github_action_job(context, "collect-coverage", {})

    counts = {"passed": 0, "failed": 0, "skipped": 0, "not_reported": 0}
    results: Dict[str, str] = {}
    duration = 0.0
    any_failed = False
    for index, batch in enumerate(batches, start=1):
        outcome = _run_sandboxed_tests(context, batch, container_suffix=f"cov{index}")
        if outcome["status"] not in {"completed", "failed"}:
            if index == 1:
                return outcome                                   # nothing ran (no Docker, no image, ...)
            outcome["message"] = f"Stopped after {index - 1} of {len(batches)} batches: {outcome.get('message', '')}"
            outcome["coverage"] = _coverage_summary(context, selected, names)
            return outcome
        any_failed = any_failed or outcome["status"] == "failed"
        duration += float(outcome.get("duration_seconds", 0.0) or 0.0)
        results.update(outcome.get("results") or {})
        for key in counts:
            counts[key] += int((outcome.get("counts") or {}).get(key, 0))

    coverage = _coverage_summary(context, selected, names)
    return {
        "status": "failed" if any_failed else "completed",
        "duration_seconds": round(duration, 2),
        "results": results,
        "counts": counts,
        "test_count": len(selected),
        "batches": len(batches),
        "coverage": coverage,
        "message": (
            f"Recorded coverage for {coverage['tests_with_line_coverage']} of {len(selected)} tests"
            + (f" in {len(batches)} sandbox runs" if len(batches) > 1 else "")
            + (f" (first {MAX_COVERAGE_TESTS} of {len(names)} tests)" if coverage["truncated"] else "")
            + ". Run the analysis again to re-rank tests using the executed lines."
        ),
    }


def _coverage_summary(context: ProjectContext, selected: List[str], all_names: List[str]) -> Dict:
    return {
        "tests_run": len(selected),
        "tests_with_line_coverage": sum(1 for name in selected if name in context.lines),
        "truncated": len(all_names) > len(selected),
    }


def _classify_test_comparison(baseline_status: str, modified_status: str) -> str:
    if baseline_status == "PASSED" and modified_status == "FAILED":
        return "CONFIRMED_REGRESSION"
    if baseline_status == "FAILED" and modified_status == "PASSED":
        return "REGRESSION_CLEARED"
    if baseline_status == modified_status == "PASSED":
        return "PASSED_IN_BOTH"
    if baseline_status == modified_status == "FAILED":
        return "FAILED_IN_BOTH"
    return "INCONCLUSIVE"


@router.post("/api/project/compare-tests")
def compare_project_tests(request: ProjectCompareTestsRequest, http_request: Request):
    try:
        context = _get_owned_context(request.session_id, http_request.state.user["user_id"])
    except IntakeError as exc:
        raise HTTPException(status_code=404, detail="Analysis session not found.") from exc
    if context.baseline_root is None:
        raise HTTPException(status_code=400, detail="This analysis has no baseline project to compare against.")
    if not request.test_names:
        raise HTTPException(status_code=400, detail="Select at least one test to compare.")
    if len(set(request.test_names)) != len(request.test_names):
        raise HTTPException(status_code=400, detail="A test may only be selected once.")

    modified_tests = context.test_locations
    baseline_tests, _ = discover_tests_and_syntax_issues(context.baseline_root)
    unknown_tests = [name for name in request.test_names if name not in modified_tests]
    if unknown_tests:
        raise HTTPException(status_code=400, detail="One or more selected tests are not in the modified project.")
    missing_baseline = [name for name in request.test_names if name not in baseline_tests]
    common_tests = [name for name in request.test_names if name in baseline_tests]
    if not common_tests:
        raise HTTPException(
            status_code=400,
            detail="None of the selected tests exist in both the baseline and modified projects.",
        )
    if github_actions.is_configured(context):
        return _queue_github_action_job(
            context,
            "compare-tests",
            {"test_names": request.test_names},
        )

    baseline_result = _run_sandboxed_tests(
        context,
        common_tests,
        project_root=context.baseline_root,
        available_tests=baseline_tests,
        persist_traces=False,
        container_suffix="baseline",
    )
    if baseline_result["status"] not in {"completed", "failed"}:
        return {
            "status": baseline_result["status"],
            "message": f"Baseline tests could not be compared: {baseline_result['message']}",
            "baseline": baseline_result,
            "modified": None,
            "comparisons": [],
            "missing_in_baseline": missing_baseline,
        }

    modified_result = _run_sandboxed_tests(
        context,
        common_tests,
        project_root=context.project_root,
        available_tests=modified_tests,
        persist_traces=True,
        container_suffix="modified",
    )
    if modified_result["status"] not in {"completed", "failed"}:
        return {
            "status": modified_result["status"],
            "message": f"Modified-project tests could not be compared: {modified_result['message']}",
            "baseline": baseline_result,
            "modified": modified_result,
            "comparisons": [],
            "missing_in_baseline": missing_baseline,
        }

    comparisons = []
    baseline_statuses = baseline_result.get("results", {})
    modified_statuses = modified_result.get("results", {})
    for test_name in common_tests:
        baseline_status = baseline_statuses.get(test_name, "NO RESULT")
        modified_status = modified_statuses.get(test_name, "NO RESULT")
        comparisons.append({
            "test_name": test_name,
            "baseline_status": baseline_status,
            "modified_status": modified_status,
            "classification": _classify_test_comparison(baseline_status, modified_status),
        })

    regression_count = sum(
        item["classification"] == "CONFIRMED_REGRESSION" for item in comparisons
    )
    comparison_report = {
        "status": "completed",
        "message": "The same selected tests ran against both project trees in the network-disabled Docker sandbox.",
        "comparisons": comparisons,
        "confirmed_regressions": regression_count,
        "missing_in_baseline": missing_baseline,
        "baseline_counts": baseline_result.get("counts", {}),
        "modified_counts": modified_result.get("counts", {}),
        "duration_seconds": round(
            baseline_result.get("duration_seconds", 0)
            + modified_result.get("duration_seconds", 0),
            2,
        ),
    }
    context.latest_report["test_comparison"] = comparison_report
    _refresh_verification_and_release(context.latest_report)
    return {
        **comparison_report,
        "baseline": baseline_result,
        "modified": modified_result,
    }


def _run_complete_test_suite(
    context: ProjectContext,
    test_names: List[str],
    project_root: Path,
    available_tests: Dict[str, str],
    container_suffix: str,
):
    results: Dict[str, str] = {}
    duration = 0.0
    batches = [
        test_names[index:index + COVERAGE_BATCH_SIZE]
        for index in range(0, len(test_names), COVERAGE_BATCH_SIZE)
    ]
    for index, batch in enumerate(batches, start=1):
        run = _run_sandboxed_tests(
            context,
            batch,
            project_root=project_root,
            available_tests=available_tests,
            persist_traces=False,
            container_suffix=f"{container_suffix}-{index}",
        )
        if run["status"] not in {"completed", "failed"}:
            return run
        results.update(run.get("results") or {})
        duration += float(run.get("duration_seconds", 0.0) or 0.0)
        if any(name not in results for name in batch):
            return {
                "status": "incomplete",
                "message": f"Pytest did not report a result for every test in batch {index}.",
                "results": results,
                "duration_seconds": round(duration, 2),
            }
    return {
        "status": "completed",
        "results": results,
        "duration_seconds": round(duration, 2),
        "batches": len(batches),
    }


@router.post("/api/project/evaluate-selection")
def evaluate_project_selection(
    request: ProjectSelectionBenchmarkRequest,
    http_request: Request,
):
    try:
        context = _get_owned_context(request.session_id, http_request.state.user["user_id"])
    except IntakeError as exc:
        raise HTTPException(status_code=404, detail="Analysis session not found.") from exc
    if context.baseline_root is None:
        raise HTTPException(status_code=400, detail="This analysis has no baseline project to compare against.")
    if context.latest_report is None:
        raise HTTPException(status_code=404, detail="Analyze the project before benchmarking test selection.")

    candidate_tests = context.latest_report.get("candidate_tests", [])
    if not candidate_tests:
        raise HTTPException(status_code=400, detail="No existing tests were discovered for this project.")
    if len(candidate_tests) > MAX_COVERAGE_TESTS:
        raise HTTPException(
            status_code=413,
            detail=f"Selection benchmarking is limited to {MAX_COVERAGE_TESTS} tests to keep full-suite comparisons bounded.",
        )

    baseline_tests, _ = discover_tests_and_syntax_issues(context.baseline_root)
    common_tests = [name for name in candidate_tests if name in baseline_tests]
    if not common_tests:
        raise HTTPException(
            status_code=400,
            detail="No tests were found in both the baseline and modified projects.",
        )
    if github_actions.is_configured(context):
        return _queue_github_action_job(
            context,
            "evaluate-selection",
            {"budget": request.budget},
        )

    baseline_run = _run_complete_test_suite(
        context,
        common_tests,
        context.baseline_root,
        baseline_tests,
        "selection-baseline",
    )
    if baseline_run["status"] != "completed":
        return {
            "status": baseline_run["status"],
            "message": f"Could not establish baseline results: {baseline_run['message']}",
        }

    modified_run = _run_complete_test_suite(
        context,
        candidate_tests,
        context.project_root,
        context.test_locations,
        "selection-modified",
    )
    if modified_run["status"] != "completed":
        return {
            "status": modified_run["status"],
            "message": f"Could not establish modified-project results: {modified_run['message']}",
        }

    baseline_statuses = baseline_run["results"]
    modified_statuses = modified_run["results"]
    comparisons = [
        {
            "test_name": name,
            "baseline_status": baseline_statuses[name],
            "modified_status": modified_statuses[name],
            "classification": _classify_test_comparison(
                baseline_statuses[name],
                modified_statuses[name],
            ),
        }
        for name in common_tests
    ]
    known_regressions = {
        item["test_name"]
        for item in comparisons
        if item["classification"] == "CONFIRMED_REGRESSION"
    }
    modified_only_failures = sorted(
        name
        for name in set(candidate_tests).difference(common_tests)
        if modified_statuses.get(name) == "FAILED"
    )

    scores = context.latest_report.get("selection_scores", {})
    weights = context.latest_report.get("selection_weights", {})
    selector = TestSelector(
        config=ChangeEchoConfig(
            weight_dependency=weights.get("dependency", 0.30),
            weight_trace=weights.get("trace", 0.35),
            weight_llm=weights.get("semantic", 0.35),
            max_test_suite_size=request.budget,
        )
    )
    strategies = [
        ("Baseline A (Dependency-Only)", "BASELINE_A_DEP_ONLY"),
        ("Baseline B (LLM-Only)", "BASELINE_B_LLM_ONLY"),
        ("ChangeEcho (Tri-Signal Fusion)", "CHANGEECHO_TRI_SIGNAL"),
    ]
    approaches = []
    for display_name, strategy in strategies:
        selection = selector.fuse_and_select(
            candidate_tests=common_tests,
            dep_scores=scores.get("dependency", {}),
            trace_scores=scores.get("trace", {}),
            llm_scores=scores.get("semantic", {}),
            strategy=strategy,
            budget_limit=request.budget,
        )
        selected = [item.test_name for item in selection.selected_tests]
        caught = sorted(set(selected).intersection(known_regressions))
        observed_failures = sorted(
            name for name in selected if modified_statuses.get(name) == "FAILED"
        )
        approaches.append({
            "name": display_name,
            "tests_selected": len(selected),
            "observed_failures": observed_failures,
            "regressions_detected": len(caught),
            "detection_rate_pct": (
                round(len(caught) / len(known_regressions) * 100.0, 1)
                if known_regressions else None
            ),
            "detection_efficiency": (
                round(len(caught) / len(selected), 3) if selected else 0.0
            ),
            "detected_test_names": caught,
            "selected_tests": selected,
        })

    ranked_scores = {
        item["name"]: (
            item["detection_rate_pct"] or 0.0,
            item["detection_efficiency"],
        )
        for item in approaches
    }
    best_score = max(ranked_scores.values(), default=(0.0, 0.0))
    leaders = [name for name, score in ranked_scores.items() if score == best_score]
    winner = leaders[0] if known_regressions and best_score[0] > 0 and len(leaders) == 1 else None

    benchmark = {
        "status": "completed",
        "message": (
            "Ground truth comes from the full common test suite: tests that passed on the baseline "
            "and failed on the modified project are confirmed regressions."
        ),
        "candidate_test_count": len(candidate_tests),
        "comparable_test_count": len(common_tests),
        "excluded_tests": sorted(set(candidate_tests).difference(common_tests)),
        "modified_only_failures": modified_only_failures,
        "known_regressions": sorted(known_regressions),
        "known_regression_count": len(known_regressions),
        "comparisons": comparisons,
        "approaches": approaches,
        "winner": winner,
        "ground_truth_available": bool(known_regressions),
        "baseline_duration_seconds": baseline_run["duration_seconds"],
        "modified_duration_seconds": modified_run["duration_seconds"],
        "duration_seconds": round(
            baseline_run["duration_seconds"] + modified_run["duration_seconds"],
            2,
        ),
    }
    if not known_regressions:
        benchmark["message"] = (
            "No confirmed regressions were found in the common test suite; "
            "all selector recall metrics are therefore unavailable."
        )
    elif winner is None:
        benchmark["message"] = (
            "Ground truth was derived from the full baseline/modified comparison, "
            "but selector results are tied or no strategy caught a confirmed regression."
        )

    context.latest_report["selection_benchmark"] = benchmark
    return benchmark


@router.post("/api/project/test-proposals/decision")
def decide_test_proposal(request: TestProposalDecisionRequest, http_request: Request):
    try:
        context = _get_owned_context(request.session_id, http_request.state.user["user_id"])
    except IntakeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if context.latest_report is None:
        raise HTTPException(status_code=404, detail="No analysis report is available for this session.")

    proposal = next(
        (item for item in context.latest_report.get("proposed_tests", []) if item["test_id"] == request.proposal_id),
        None,
    )
    if proposal is None:
        raise HTTPException(status_code=404, detail="Test proposal not found.")
    if proposal.get("status") != "PROPOSED":
        raise HTTPException(status_code=409, detail="Only draft proposals can be approved or rejected.")
    if request.decision == "APPROVED" and not proposal.get("code"):
        raise HTTPException(status_code=400, detail="This proposal does not contain executable test code.")

    proposal["status"] = request.decision
    return {"proposal": proposal}


def _run_sandboxed_test_proposals(context: ProjectContext, proposals: List[Dict]):
    """Materialize approved drafts temporarily and delegate execution to the Docker runner."""
    tests_dir = context.project_root / "tests"
    tests_dir_existed = tests_dir.exists()
    tests_dir.mkdir(parents=True, exist_ok=True)
    materialized = []
    registered_names = []
    try:
        for proposal in proposals:
            code = proposal.get("code", "")
            test_name = proposal.get("test_name", "")
            if len(code) > 20000 or not re.fullmatch(r"test_[A-Za-z0-9_]{1,100}", test_name):
                return {"status": "invalid_proposal", "message": "A proposal has invalid or oversized test code."}
            try:
                tree = ast.parse(code)
            except SyntaxError:
                return {"status": "invalid_proposal", "message": "A proposal contains invalid Python test code."}
            if not any(
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == test_name
                for node in tree.body
            ):
                return {"status": "invalid_proposal", "message": "A proposal does not define its declared pytest test function."}

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                prefix="test_changeecho_generated_",
                suffix=".py",
                dir=tests_dir,
                delete=False,
            ) as generated_file:
                generated_file.write(code)
                generated_path = Path(generated_file.name)
            node_id = f"{generated_path.relative_to(context.project_root).as_posix()}::{test_name}"
            context.test_locations[node_id] = node_id
            registered_names.append(node_id)
            materialized.append((proposal, node_id, generated_path))

        result = _run_sandboxed_tests(context, registered_names)
        if result["status"] in {"completed", "failed"}:
            for proposal, node_id, _ in materialized:
                status = result.get("results", {}).get(node_id, "NO RESULT")
                proposal["status"] = "EXECUTED"
                proposal["execution_result"] = {
                    "status": status,
                    "observed": status in {"PASSED", "FAILED", "SKIPPED"},
                    "message": result.get("message", ""),
                }
        return result
    finally:
        for node_id in registered_names:
            context.test_locations.pop(node_id, None)
        for _, _, generated_path in materialized:
            generated_path.unlink(missing_ok=True)
        if not tests_dir_existed:
            try:
                tests_dir.rmdir()
            except OSError:
                pass


def _materialize_test_proposals(project_root: Path, proposals: List[Dict]):
    tests_dir = project_root / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    validated = []
    for proposal in proposals:
        code = proposal.get("code", "")
        test_name = proposal.get("test_name", "")
        if len(code) > 20000 or not re.fullmatch(r"test_[A-Za-z0-9_]{1,100}", test_name):
            raise ValueError("A proposal has invalid or oversized test code.")
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            raise ValueError("A proposal contains invalid Python test code.") from exc
        if not any(
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == test_name
            for node in tree.body
        ):
            raise ValueError("A proposal does not define its declared pytest test function.")
        validated.append((proposal, code, test_name))

    materialized = []
    for proposal, code, test_name in validated:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="test_changeecho_generated_",
            suffix=".py",
            dir=tests_dir,
            delete=False,
        ) as generated_file:
            generated_file.write(code)
            generated_path = Path(generated_file.name)
        node_id = f"{generated_path.relative_to(project_root).as_posix()}::{test_name}"
        materialized.append((proposal, node_id, generated_path))
    return materialized


def _cleanup_materialized_proposals(project_root: Path, materialized, tests_dir_existed: bool):
    for _, _, generated_path in materialized:
        generated_path.unlink(missing_ok=True)
    if not tests_dir_existed:
        try:
            (project_root / "tests").rmdir()
        except OSError:
            pass


@router.post("/api/project/run-test-proposals")
def run_test_proposals(request: RunTestProposalsRequest, http_request: Request):
    try:
        context = _get_owned_context(request.session_id, http_request.state.user["user_id"])
    except IntakeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if context.latest_report is None:
        raise HTTPException(status_code=404, detail="No analysis report is available for this session.")

    proposals_by_id = {
        item["test_id"]: item for item in context.latest_report.get("proposed_tests", [])
    }
    if len(set(request.proposal_ids)) != len(request.proposal_ids):
        raise HTTPException(status_code=400, detail="A proposal may only be selected once.")
    proposals = [proposals_by_id.get(proposal_id) for proposal_id in request.proposal_ids]
    if any(proposal is None for proposal in proposals):
        raise HTTPException(status_code=404, detail="One or more test proposals were not found.")
    if any(proposal["status"] != "APPROVED" for proposal in proposals):
        raise HTTPException(status_code=409, detail="Only approved test proposals can be executed.")
    if not context.latest_report.get("sandbox_configured"):
        raise HTTPException(status_code=503, detail="Test execution is disabled until a trusted Docker image is configured.")
    if github_actions.is_configured(context):
        return _queue_github_action_job(
            context,
            "run-test-proposals",
            {"proposal_ids": request.proposal_ids, "proposals": proposals},
        )

    result = _run_sandboxed_test_proposals(context, proposals)
    if result["status"] in {"completed", "failed"}:
        context.latest_report["proposal_execution"] = {
            key: result[key]
            for key in ("status", "counts", "duration_seconds", "message")
            if key in result
        }
        _refresh_verification_and_release(context.latest_report)
    return result


@router.post("/api/project/compare-test-proposals")
def compare_test_proposals(request: CompareTestProposalsRequest, http_request: Request):
    try:
        context = _get_owned_context(request.session_id, http_request.state.user["user_id"])
    except IntakeError as exc:
        raise HTTPException(status_code=404, detail="Analysis session not found.") from exc
    if context.latest_report is None:
        raise HTTPException(status_code=404, detail="No analysis report is available for this session.")
    if context.baseline_root is None:
        raise HTTPException(status_code=400, detail="This analysis has no baseline project to compare against.")
    if not context.latest_report.get("sandbox_configured"):
        raise HTTPException(status_code=503, detail="Test execution is disabled until a trusted Docker image is configured.")
    if len(set(request.proposal_ids)) != len(request.proposal_ids):
        raise HTTPException(status_code=400, detail="A proposal may only be selected once.")

    proposals_by_id = {
        item["test_id"]: item for item in context.latest_report.get("proposed_tests", [])
    }
    proposals = [proposals_by_id.get(proposal_id) for proposal_id in request.proposal_ids]
    if any(proposal is None for proposal in proposals):
        raise HTTPException(status_code=404, detail="One or more test proposals were not found.")
    if any(proposal["status"] not in {"APPROVED", "EXECUTED"} for proposal in proposals):
        raise HTTPException(status_code=409, detail="Only approved test proposals can be compared.")
    if github_actions.is_configured(context):
        return _queue_github_action_job(
            context,
            "compare-test-proposals",
            {"proposal_ids": request.proposal_ids, "proposals": proposals},
        )

    baseline_root = context.baseline_root
    modified_root = context.project_root
    baseline_tests_dir_existed = (baseline_root / "tests").exists()
    modified_tests_dir_existed = (modified_root / "tests").exists()
    baseline_materialized = []
    modified_materialized = []
    try:
        try:
            baseline_materialized = _materialize_test_proposals(baseline_root, proposals)
            modified_materialized = _materialize_test_proposals(modified_root, proposals)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        baseline_tests, _ = discover_tests_and_syntax_issues(baseline_root)
        modified_tests = dict(context.test_locations)
        baseline_tests.update({node_id: node_id for _, node_id, _ in baseline_materialized})
        modified_tests.update({node_id: node_id for _, node_id, _ in modified_materialized})
        baseline_nodes = [node_id for _, node_id, _ in baseline_materialized]
        modified_nodes = [node_id for _, node_id, _ in modified_materialized]

        baseline_result = _run_sandboxed_tests(
            context,
            baseline_nodes,
            project_root=baseline_root,
            available_tests=baseline_tests,
            persist_traces=False,
            container_suffix="proposal-baseline",
        )
        if baseline_result["status"] not in {"completed", "failed"}:
            return {
                "status": baseline_result["status"],
                "message": f"Baseline proposals could not be compared: {baseline_result['message']}",
                "comparisons": [],
            }

        modified_result = _run_sandboxed_tests(
            context,
            modified_nodes,
            project_root=modified_root,
            available_tests=modified_tests,
            persist_traces=False,
            container_suffix="proposal-modified",
        )
        if modified_result["status"] not in {"completed", "failed"}:
            return {
                "status": modified_result["status"],
                "message": f"Modified-project proposals could not be compared: {modified_result['message']}",
                "comparisons": [],
            }

        baseline_statuses = baseline_result.get("results", {})
        modified_statuses = modified_result.get("results", {})
        comparisons = []
        for (proposal, baseline_node, _), (_, modified_node, _) in zip(
            baseline_materialized,
            modified_materialized,
        ):
            baseline_status = baseline_statuses.get(baseline_node, "NO RESULT")
            modified_status = modified_statuses.get(modified_node, "NO RESULT")
            item = {
                "proposal_id": proposal["test_id"],
                "test_name": proposal["test_name"],
                "baseline_status": baseline_status,
                "modified_status": modified_status,
                "classification": _classify_test_comparison(baseline_status, modified_status),
            }
            comparisons.append(item)
            proposal["status"] = "EXECUTED"
            proposal["comparison_result"] = item

        comparison_report = {
            "status": "completed",
            "message": "The same approved proposals ran against baseline and modified projects in separate network-disabled Docker containers.",
            "comparisons": comparisons,
            "confirmed_regressions": sum(
                item["classification"] == "CONFIRMED_REGRESSION" for item in comparisons
            ),
            "baseline_counts": baseline_result.get("counts", {}),
            "modified_counts": modified_result.get("counts", {}),
            "duration_seconds": round(
                baseline_result.get("duration_seconds", 0)
                + modified_result.get("duration_seconds", 0),
                2,
            ),
        }
        context.latest_report["proposal_comparison"] = comparison_report
        _refresh_verification_and_release(context.latest_report)
        return comparison_report
    finally:
        _cleanup_materialized_proposals(baseline_root, baseline_materialized, baseline_tests_dir_existed)
        _cleanup_materialized_proposals(modified_root, modified_materialized, modified_tests_dir_existed)