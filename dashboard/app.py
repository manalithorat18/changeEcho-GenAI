"""
ChangeEcho: Interactive Streamlit Dashboard.
Visualizes:
1. Git Diff & Change Detection
2. Tri-Signal Analysis (Dependency Graph, Execution Traces, GenAI Reasoning)
3. Prioritized Minimal Test Suite & Real-Time Pytest Execution
4. Comparative Benchmark (Baseline A vs Baseline B vs ChangeEcho)
"""
import inspect
import json
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

# Configure page
st.set_page_config(
    page_title="ChangeEcho - GenAI Impact Analysis & Regression Testing",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded"
)

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.change_analyzer import ChangeAnalyzer
from src.config import DEFAULT_CONFIG
from src.dependency_analyzer import DependencyAnalyzer
from src.evaluator import Evaluator
from src.llm_reasoner import LLMReasoner
from src.report_generator import ReportGenerator
from src.test_runner import TestRunner
from src.test_selector import TestSelector
from src.trace_analyzer import ExecutionTracer

ELIGIBILITY_FILE = REPO_ROOT / "examples" / "placement_portal" / "eligibility.py"


def get_current_code() -> str:
    with open(ELIGIBILITY_FILE, "r", encoding="utf-8") as f:
        return f.read()


def apply_mutation():
    code = get_current_code()
    if "return student.cgpa >= company.min_cgpa" in code:
        code = code.replace(
            "return student.cgpa >= company.min_cgpa",
            "return student.cgpa > company.min_cgpa"
        )
        with open(ELIGIBILITY_FILE, "w", encoding="utf-8") as f:
            f.write(code)
        # Clear cached execution results to force re-run on new code
        st.session_state.pop("exec_summary", None)
        st.session_state.pop("eval_report", None)
        st.sidebar.success("Applied Mutation: '>= ' -> '>' (Bug introduced)")


def revert_mutation():
    code = get_current_code()
    if "return student.cgpa > company.min_cgpa" in code:
        code = code.replace(
            "return student.cgpa > company.min_cgpa",
            "return student.cgpa >= company.min_cgpa"
        )
        with open(ELIGIBILITY_FILE, "w", encoding="utf-8") as f:
            f.write(code)
        st.session_state.pop("exec_summary", None)
        st.session_state.pop("eval_report", None)
        st.sidebar.info("Reverted back to baseline: '>=' (Clean)")


def discover_tests_and_traces():
    tracer = ExecutionTracer(target_module_prefix="examples")
    from examples.placement_portal.tests import test_placement
    import examples.placement_portal.models as models

    tech_corp = models.Company(id="COMP_01", name="TechCorp", min_cgpa=7.5)
    test_funcs = [
        name for name, obj in inspect.getmembers(test_placement, inspect.isfunction)
        if name.startswith("test_")
    ]

    for name in test_funcs:
        func = getattr(test_placement, name)
        sig = inspect.signature(func)
        if "tech_corp" in sig.parameters:
            tracer.trace_test_function(name, func, tech_corp=tech_corp)
        else:
            tracer.trace_test_function(name, func)

    return test_funcs, tracer


# Custom CSS for polished dark-mode aesthetic
st.markdown("""
<style>
    .main-header {
        background: linear-gradient(135deg, #4f46e5 0%, #7c3aed 100%);
        padding: 24px;
        border-radius: 14px;
        color: white;
        margin-bottom: 24px;
        box-shadow: 0 4px 20px rgba(79, 70, 229, 0.25);
    }
    .metric-card {
        background: #1e293b;
        border: 1px solid #334155;
        border-radius: 10px;
        padding: 16px;
        text-align: center;
    }
    .metric-value {
        font-size: 2rem;
        font-weight: 700;
        color: #38bdf8;
    }
</style>
""", unsafe_allow_html=True)

# Main Banner
st.markdown("""
<div class="main-header">
    <h1 style="margin: 0; font-size: 2.2rem;">⚡ ChangeEcho</h1>
    <p style="margin: 8px 0 0 0; opacity: 0.9; font-size: 1.1rem;">
        GenAI Change Impact Analysis & Tri-Signal Regression Testing System
    </p>
</div>
""", unsafe_allow_html=True)

# Sidebar Controls
st.sidebar.header("⚙️ Experiment Controls")
current_code = get_current_code()
is_mutated = "return student.cgpa > company.min_cgpa" in current_code

st.sidebar.markdown(f"**Current State:** {'🔴 MUTATED (`>` Buggy)' if is_mutated else '🟢 BASELINE (`>=` Clean)'}")

col_s1, col_s2 = st.sidebar.columns(2)
with col_s1:
    if st.button("Apply Mutation", use_container_width=True):
        apply_mutation()
        st.rerun()
with col_s2:
    if st.button("Revert Code", use_container_width=True):
        revert_mutation()
        st.rerun()

st.sidebar.divider()
budget_limit = st.sidebar.slider("Test Execution Budget", min_value=1, max_value=9, value=3)

# Tab Navigation
tab1, tab2, tab3, tab4 = st.tabs([
    "🔍 Tri-Signal Analysis",
    "🧪 Prioritized Regression Suite",
    "📈 Comparative Evaluation",
    "💡 Viva & Concept Guide"
])

# Execute pipeline logic
candidate_tests, tracer = discover_tests_and_traces()
change_analyzer = ChangeAnalyzer(repo_root=str(REPO_ROOT))
raw_diff = change_analyzer.get_git_diff(path_filter="examples/placement_portal")

if not raw_diff.strip():
    if is_mutated:
        raw_diff = """
diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa
"""
    else:
        raw_diff = "No uncommitted changes detected. Codebase matches clean baseline."

change_res = change_analyzer.parse_diff(raw_diff)
modified_func_names = [f.function_name for f in change_res.modified_functions] or ["is_eligible"]

dep_analyzer = DependencyAnalyzer(root_dir=str(REPO_ROOT / "examples" / "placement_portal"))
dep_analyzer.build_call_graph()
dep_res = dep_analyzer.compute_impact(modified_func_names)

test_dep_scores = {}
for test in candidate_tests:
    called_fns = tracer.matrix.test_traces.get(test, set())
    max_dep = max([dep_res.dependency_scores.get(fn, 0.0) for fn in called_fns] or [0.0])
    test_dep_scores[test] = round(max_dep, 3)

trace_scores = tracer.compute_trace_scores(modified_func_names, dep_res.affected_functions)

affected_callers = [f for f, d in dep_res.affected_functions.items() if d > 0]
reasoner = LLMReasoner()
llm_res = reasoner.reason_about_change(
    diff_text=raw_diff,
    modified_functions=modified_func_names,
    affected_workflows=affected_callers,
    candidate_tests=candidate_tests
)

selector = TestSelector()
selection_res = selector.fuse_and_select(
    candidate_tests=candidate_tests,
    dep_scores=test_dep_scores,
    trace_scores=trace_scores,
    llm_scores=llm_res.test_semantic_scores,
    strategy="CHANGEECHO_TRI_SIGNAL",
    budget_limit=budget_limit
)

runner = TestRunner(repo_root=str(REPO_ROOT))
test_file_path = "examples/placement_portal/tests/test_placement.py"
test_names_to_run = [t.test_name for t in selection_res.selected_tests]

# Cache test execution so tab switches don't re-run pytest unnecessarily
if "exec_summary" not in st.session_state:
    st.session_state["exec_summary"] = runner.run_selected_tests(test_names_to_run, test_file_path)

exec_summary = st.session_state["exec_summary"]

with tab1:
    st.subheader("1. Code Change Detection (Git Diff)")
    st.code(raw_diff, language="diff")

    st.divider()
    st.subheader("2. Tri-Signal Analysis Breakdown")

    col_sig1, col_sig2, col_sig3 = st.columns(3)

    with col_sig1:
        st.markdown("### 🕸️ Signal 1: Dependency Graph")
        st.write("**Modified Function:**", f"`{', '.join(modified_func_names)}`")
        st.write("**Downstream Blast Radius:**")
        for caller in affected_callers:
            st.markdown(f"- 🔄 `{caller}` (calls `{modified_func_names[0]}`)")
        st.caption("Captures where changes can structurally propagate.")

    with col_sig2:
        st.markdown("### ⏱️ Signal 2: Execution Traces")
        trace_data = []
        for t, fns in tracer.matrix.test_traces.items():
            trace_data.append({
                "Test": t,
                "Calls Modified": "✅ Yes" if any(fn in fns for fn in modified_func_names) else "❌ No",
                "Executed Functions": ", ".join(fns)
            })
        st.dataframe(pd.DataFrame(trace_data), use_container_width=True, hide_index=True)
        st.caption("Captures which functions were actually executed at runtime.")

    with col_sig3:
        st.markdown("### 🧠 Signal 3: GenAI Reasoning")
        st.write(f"**Engine:** `{llm_res.source}`")
        if llm_res.is_boundary_regression:
            st.error("⚠️ Boundary Mutation Detected: `>=` to `>` excludes exact boundary CGPA!")
        st.info(f"**Semantic Insight:** {llm_res.change_summary}")
        st.write("**Hypotheses:**")
        for h in llm_res.hypotheses:
            st.markdown(f"- {h}")

with tab2:
    col_t2_head, col_t2_btn = st.columns([3, 1])
    with col_t2_head:
        st.subheader("🧪 Prioritized Minimal Regression Test Suite")
    with col_t2_btn:
        if st.button("🔄 Re-Execute Tests", use_container_width=True):
            st.session_state["exec_summary"] = runner.run_selected_tests(test_names_to_run, test_file_path)
            st.rerun()

    st.write(f"Selected **{len(selection_res.selected_tests)}** highest-value tests out of **{len(candidate_tests)}** candidates (Budget: {budget_limit}).")

    result_lookup = {r.test_name: r for r in exec_summary.results}

    table_rows = []
    for test in selection_res.selected_tests:
        res_item = result_lookup.get(test.test_name)
        status = res_item.status if res_item else "PENDING"
        table_rows.append({
            "Rank": test.rank,
            "Test Name": test.test_name,
            "Total Score": test.total_score,
            "Dep Score": test.score_dep,
            "Trace Score": test.score_trace,
            "LLM Score": test.score_llm,
            "Status": "❌ REGRESSION" if status == "FAILED" else ("✅ PASSED" if status == "PASSED" else status),
            "Rationale": test.selection_rationale
        })

    st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)

    col_m1, col_m2, col_m3, col_m4 = st.columns(4)
    with col_m1:
        st.metric("Tests Executed", f"{exec_summary.total_tests_run} / {len(candidate_tests)}")
    with col_m2:
        st.metric("Regressions Detected", len(exec_summary.detected_regressions))
    with col_m3:
        st.metric("Execution Cost", f"{exec_summary.total_duration_seconds}s")
    with col_m4:
        efficiency = len(exec_summary.detected_regressions) / max(exec_summary.total_tests_run, 1)
        st.metric("Detection Efficiency", f"{efficiency:.2f} regr/test")

    if exec_summary.detected_regressions:
        st.subheader("⚠️ Detected Regressions Root-Cause Details")
        for reg in exec_summary.detected_regressions:
            with st.expander(f"Regression in `{reg.test_name}` ({reg.duration_seconds}s)"):
                st.code(reg.error_message, language="text")

with tab3:
    col_t3_head, col_t3_btn = st.columns([3, 1])
    with col_t3_head:
        st.subheader("📊 Comparative Benchmark: ChangeEcho vs Baselines")
    with col_t3_btn:
        if st.button("🔄 Re-Run Benchmark", use_container_width=True):
            evaluator = Evaluator(test_runner=runner, test_selector=selector)
            st.session_state["eval_report"] = evaluator.run_comparative_experiment(
                candidate_tests=candidate_tests,
                dep_scores=test_dep_scores,
                trace_scores=trace_scores,
                llm_scores=llm_res.test_semantic_scores,
                test_file_path=test_file_path,
                total_known_regressions=3,
                budget_limit=budget_limit
            )
            st.rerun()

    st.write("Comparing **Baseline A (Dependency-Only)**, **Baseline B (LLM-Only)**, and **ChangeEcho (Tri-Signal Fusion)**.")

    if "eval_report" not in st.session_state:
        evaluator = Evaluator(test_runner=runner, test_selector=selector)
        st.session_state["eval_report"] = evaluator.run_comparative_experiment(
            candidate_tests=candidate_tests,
            dep_scores=test_dep_scores,
            trace_scores=trace_scores,
            llm_scores=llm_res.test_semantic_scores,
            test_file_path=test_file_path,
            total_known_regressions=3,
            budget_limit=budget_limit
        )

    eval_report = st.session_state["eval_report"]

    bench_data = []
    for name, m in eval_report.approaches.items():
        bench_data.append({
            "Approach": name,
            "Tests Executed": m.tests_executed,
            "Regressions Caught": m.regressions_detected,
            "Detection Rate (%)": f"{m.detection_rate_pct}%",
            "Detection Efficiency": m.detection_efficiency,
            "Execution Time (s)": m.execution_time_seconds
        })

    bench_df = pd.DataFrame(bench_data)
    st.table(bench_df)

    # Bar chart for efficiency
    st.subheader("Detection Efficiency Comparison (Regressions per Test Execution)")
    chart_df = pd.DataFrame({
        "Approach": [d["Approach"] for d in bench_data],
        "Efficiency (Regressions / Test)": [d["Detection Efficiency"] for d in bench_data]
    }).set_index("Approach")
    st.bar_chart(chart_df)

    st.success(
        f"🏆 **Winner: {eval_report.winner_approach}** achieved "
        f"**+{eval_report.efficiency_gain_over_baseline_a_pct}% higher efficiency** over Baseline A!"
    )

with tab4:
    st.subheader("💡 Viva & Presentation Quick Reference")
    st.markdown("""
### 1. What is ChangeEcho?
ChangeEcho is a GenAI-powered change impact analysis and regression test selection platform that identifies the hidden ripple effects of code changes and selects a minimal, prioritized regression test suite.

### 2. The 3 Signals Combined:
1. **Dependency Graph (Static):** Shows which functions and workflows are connected in the call graph.
2. **Execution Traces (Dynamic):** Shows which tests and paths actually executed at runtime.
3. **GenAI Reasoning (Semantic):** Interprets what the change *means* (e.g. boundary operator changed from `>=` to `>`) to target subtle behavioral regressions.

### 3. Key Evaluation Metric:
$$\\text{Detection Efficiency} = \\frac{\\text{Distinct Regressions Detected}}{\\text{Tests Executed}}$$
ChangeEcho detects more real bugs with fewer test executions, saving CI/CD computing time and budget.
""")
