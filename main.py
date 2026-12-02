"""
ChangeEcho: Main CLI Entry Point & Pipeline Orchestrator.
Coordinates:
1. Change Detection (Git Diff / AST)
2. Static Dependency Graph Analysis
3. Dynamic Execution Trace Extraction
4. GenAI Semantic Reasoning
5. Tri-Signal Prioritization & Test Selection
6. Regression Test Execution (Pytest)
7. Multi-Format Report Generation (CLI, JSON, HTML)
8. Comparative Baseline Evaluation (optional via --evaluate)
"""
import argparse
import inspect
import os
import sys
from pathlib import Path
from typing import Dict, List, Set

# Ensure repo root is on python path
REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

from src.agents import ChangeEchoSupervisor
from src.change_analyzer import ChangeAnalyzer
from src.config import DEFAULT_CONFIG
from src.dependency_analyzer import DependencyAnalyzer
from src.evaluator import Evaluator
from src.llm_reasoner import LLMReasoner
from src.report_generator import ReportGenerator
from src.test_runner import TestRunner
from src.test_selector import TestSelector
from src.trace_analyzer import ExecutionTracer


def setup_demo_mutation(revert: bool = False) -> str:
    """
    Applies or reverts the canonical boundary mutation in eligibility.py:
    Baseline: return student.cgpa >= company.min_cgpa
    Mutated:  return student.cgpa > company.min_cgpa
    """
    eligibility_file = REPO_ROOT / "examples" / "placement_portal" / "eligibility.py"
    with open(eligibility_file, "r", encoding="utf-8") as f:
        code = f.read()

    if revert:
        if "return student.cgpa > company.min_cgpa" in code:
            code = code.replace(
                "return student.cgpa > company.min_cgpa",
                "return student.cgpa >= company.min_cgpa"
            )
            with open(eligibility_file, "w", encoding="utf-8") as f:
                f.write(code)
            print("[INFO] Reverted eligibility.py back to baseline (>=).")
        return code

    # Apply mutation
    if "return student.cgpa >= company.min_cgpa" in code:
        code = code.replace(
            "return student.cgpa >= company.min_cgpa",
            "return student.cgpa > company.min_cgpa"
        )
        with open(eligibility_file, "w", encoding="utf-8") as f:
            f.write(code)
        print("[INFO] Applied boundary mutation to eligibility.py: '>=' -> '>'.")
    return code


def discover_tests_and_traces(test_module_path: str) -> Tuple_Traces:
    """Discovers test functions and dynamically records their execution traces."""
    tracer = ExecutionTracer(target_module_prefix="examples")

    # Import test functions dynamically
    from examples.placement_portal.tests import test_placement
    import examples.placement_portal.models as models

    tech_corp = models.Company(id="COMP_01", name="TechCorp", min_cgpa=7.5)

    test_funcs = [
        name for name, obj in inspect.getmembers(test_placement, inspect.isfunction)
        if name.startswith("test_")
    ]

    for name in test_funcs:
        func = getattr(test_placement, name)
        # Check if function takes fixture
        sig = inspect.signature(func)
        if "tech_corp" in sig.parameters:
            tracer.trace_test_function(name, func, tech_corp=tech_corp)
        else:
            tracer.trace_test_function(name, func)

    return test_funcs, tracer


Tuple_Traces = tuple


def run_pipeline(args):
    print("=" * 70)
    print("ChangeEcho: GenAI Change Impact Analysis & Regression Testing System")
    print("=" * 70)

    # 0. Demo Mutation handling
    if args.mutate:
        setup_demo_mutation(revert=False)
    elif args.revert:
        setup_demo_mutation(revert=True)
        return

    # Step 1: Detect Code Change (Git Diff or Custom User Input)
    change_analyzer = ChangeAnalyzer(repo_root=str(REPO_ROOT))
    if getattr(args, "diff_text", None):
        raw_diff = args.diff_text
        print("[INPUT] Loaded custom inline diff from --diff-text.")
    elif getattr(args, "diff_file", None) and os.path.exists(args.diff_file):
        with open(args.diff_file, "r", encoding="utf-8") as f:
            raw_diff = f.read()
        print(f"[INPUT] Loaded custom patch file from: {args.diff_file}")
    else:
        raw_diff = change_analyzer.get_git_diff(path_filter="examples/placement_portal")

    if not raw_diff or not raw_diff.strip():
        # Fallback synthetic diff for demonstration if git diff is clean
        raw_diff = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa"""
        print("[NOTICE] No uncommitted git diff found. Utilizing reference boundary mutation diff.")

    # Step 1: Multi-Agent Change Understanding (Supervisor + Change Understanding Agent)
    supervisor = ChangeEchoSupervisor()
    agent_state, agent_summary = supervisor.analyze_change(diff_text=raw_diff, project_root=str(REPO_ROOT))
    cu_data = agent_summary.change_understanding or {}

    change_res = change_analyzer.parse_diff(raw_diff)
    modified_func_names = [f.function_name for f in change_res.modified_functions]
    if not modified_func_names:
        modified_func_names = ["is_eligible"]

    print(f"\n[Step 1: Multi-Agent Change Understanding ({agent_summary.status})]")
    print(f"         Modified Functions: {', '.join(modified_func_names)}")
    print(f"         Intended Change   : {cu_data.get('intended_change', 'N/A')}")
    print(f"         Unintended Risk   : [{cu_data.get('risk_level', 'LOW')}] {cu_data.get('unintended_risk', 'N/A')}")
    print(f"         Evidence Items    : {agent_summary.evidence_count} logged in Evidence Ledger")

    # Step 2: Multi-Agent Impact Investigation (Call Graph, Multi-Hop Callers, Workflows)
    impact_data = agent_summary.impact_investigation or {}
    direct_callers = impact_data.get("direct_callers", [])
    indirect_callers = impact_data.get("indirect_callers", [])
    workflows = [w["workflow_name"] for w in impact_data.get("workflow_impacts", [])]
    discrepancies = impact_data.get("discrepancies", [])

    dep_analyzer = DependencyAnalyzer(root_dir=str(REPO_ROOT / "examples" / "placement_portal"))
    dep_analyzer.build_call_graph()
    dep_res = dep_analyzer.compute_impact(modified_func_names)
    affected_callers = [f for f, d in dep_res.affected_functions.items() if d > 0]

    print(f"\n[Step 2: Multi-Agent Impact Investigation]")
    print(f"         Direct Callers   : {', '.join(direct_callers) or 'None'}")
    print(f"         Indirect Callers : {', '.join(indirect_callers) or 'None'}")
    print(f"         Impacted Workflows: {', '.join(workflows) or 'None'}")
    if discrepancies:
        for disc in discrepancies:
            print(f"         [!] Discrepancy  : {disc.get('description', '')}")

    # Step 3: Multi-Agent Test Gap & Generation Agent (Worker 3)
    gap_data = agent_summary.test_gap or {}
    gaps_list = gap_data.get("gaps", [])
    proposed_tests = gap_data.get("proposed_tests", [])
    print(f"\n[Step 3: Multi-Agent Test Gap & Generation Agent]")
    print(f"         Test Gaps Found : {len(gaps_list)}")
    for g in gaps_list[:2]:
        print(f"         - [{g.get('severity')}] {g.get('kind')}: {g.get('description')}")
    print(f"         Proposed Tests  : {len(proposed_tests)} targeted pytest scenario(s)")
    for t in proposed_tests[:2]:
        print(f"           * {t.get('test_name')} ({t.get('category')})")

    # Step 4: Dynamic Execution Tracing
    candidate_tests, tracer = discover_tests_and_traces(
        test_module_path="examples/placement_portal/tests/test_placement.py"
    )
    trace_scores = tracer.compute_trace_scores(modified_func_names, dep_res.affected_functions)
    print(f"[Step 3] Dynamic Tracer: Instrumented {len(candidate_tests)} candidate tests.")

    # Step 4: GenAI Semantic Reasoning
    reasoner = LLMReasoner()
    llm_res = reasoner.reason_about_change(
        diff_text=raw_diff,
        modified_functions=modified_func_names,
        affected_workflows=affected_callers,
        candidate_tests=candidate_tests
    )
    print(f"[Step 4] GenAI Reasoner ({llm_res.source}):")
    print(f"         Summary: {llm_res.change_summary}")
    print(f"         Boundary Risk: {'CRITICAL BOUNDARY REGRESSION' if llm_res.is_boundary_regression else 'LOW'}")

    # Map static dependency scores to each candidate test based on functions exercised
    test_dep_scores = {}
    for test in candidate_tests:
        called_fns = tracer.matrix.test_traces.get(test, set())
        max_dep = max([dep_res.dependency_scores.get(fn, 0.0) for fn in called_fns] or [0.0])
        test_dep_scores[test] = round(max_dep, 3)

    # Step 5: Multi-Agent Test Strategy & Tri-Signal Fusion
    selector = TestSelector()
    selection_res = selector.fuse_and_select(
        candidate_tests=candidate_tests,
        dep_scores=test_dep_scores,
        trace_scores=trace_scores,
        llm_scores=llm_res.test_semantic_scores,
        strategy="CHANGEECHO_TRI_SIGNAL",
        budget_limit=args.budget
    )
    strat_data = agent_summary.test_strategy or {}
    budget_tradeoff = strat_data.get("budget_tradeoff") or {}
    print(f"\n[Step 5: Multi-Agent Test Strategy Agent]")
    print(f"         Budget Limit     : {budget_tradeoff.get('budget_limit', args.budget or 10)}")
    print(f"         Coverage Status  : {budget_tradeoff.get('coverage_adequacy', 'OPTIMAL')}")
    print(f"         Selected Tests   : {len(selection_res.selected_tests)} of {len(candidate_tests)}")
    for item in (strat_data.get("test_plan") or [])[:3]:
        print(f"         - [Rank #{item.get('rank')}] {item.get('test_name')} ({item.get('decision')})")

    # Step 6: Execute Prioritized Regression Tests
    test_runner = TestRunner(repo_root=str(REPO_ROOT))
    test_file_path = "examples/placement_portal/tests/test_placement.py"
    test_names_to_run = [t.test_name for t in selection_res.selected_tests]

    print(f"[Step 6] Running prioritized tests via pytest...")
    exec_summary = test_runner.run_selected_tests(test_names_to_run, test_file_path)

    # Step 7: Multi-Format Report Generation
    reporter = ReportGenerator(output_dir=str(REPO_ROOT / "reports"))
    reporter.print_cli_summary(change_res, dep_res, llm_res, selection_res, exec_summary)
    json_path = reporter.save_json_report(change_res, dep_res, llm_res, selection_res, exec_summary)
    html_path = reporter.save_html_report(change_res, dep_res, llm_res, selection_res, exec_summary)

    print(f"\n[Generated Reports]")
    print(f"- JSON Artifact: {json_path}")
    print(f"- HTML Interactive Report: {html_path}")

    # Step 8: Optional Comparative Evaluation (Baselines A & B)
    if args.evaluate:
        print("\n" + "=" * 70)
        print("[Step 8] Running Benchmark Evaluation vs Baseline A & Baseline B")
        print("=" * 70)
        evaluator = Evaluator(test_runner=test_runner, test_selector=selector)
        eval_report = evaluator.run_comparative_experiment(
            candidate_tests=candidate_tests,
            dep_scores=test_dep_scores,
            trace_scores=trace_scores,
            llm_scores=llm_res.test_semantic_scores,
            test_file_path=test_file_path,
            known_regression_tests={
                name.strip()
                for name in args.known_regression_tests.split(",")
                if name.strip()
            },
            budget_limit=args.budget
        )
        evaluator.display_evaluation_table(eval_report)
        eval_json = REPO_ROOT / "reports" / "benchmark_evaluation.json"
        evaluator.save_evaluation_json(eval_report, str(eval_json))
        print(f"- Benchmark JSON Artifact: {eval_json}")


def main():
    parser = argparse.ArgumentParser(description="ChangeEcho: GenAI Change Impact Analysis & Regression Testing")
    parser.add_argument("--mutate", action="store_true", help="Apply the boundary mutation (>= to >) to eligibility.py")
    parser.add_argument("--revert", action="store_true", help="Revert eligibility.py to original baseline (>=)")
    parser.add_argument("--evaluate", action="store_true", help="Run comparative benchmark evaluation against Baselines A & B")
    parser.add_argument("--budget", type=int, default=None, help="Maximum number of tests to select and run")
    parser.add_argument(
        "--known-regression-tests",
        default="",
        help="Comma-separated test names known to fail only on the changed code; enables verified recall metrics",
    )
    parser.add_argument("--diff-file", type=str, default=None, help="Path to a unified .diff or .patch file to analyze")
    parser.add_argument("--diff-text", type=str, default=None, help="Inline unified diff string to analyze")

    args = parser.parse_args()
    run_pipeline(args)


if __name__ == "__main__":
    main()
