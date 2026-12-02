"""
ChangeEcho: Interactive Streamlit Dashboard.
Visualizes:
1. Input Management & Change Detection (Live Code, Git Diff, Before/After View)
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
from src.config import DEFAULT_CONFIG, ChangeEchoConfig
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


def save_code_to_disk(new_code: str):
    with open(ELIGIBILITY_FILE, "w", encoding="utf-8") as f:
        f.write(new_code)
    st.session_state.pop("exec_summary", None)
    st.session_state.pop("eval_report", None)


def apply_mutation():
    code = get_current_code()
    if "return student.cgpa >= company.min_cgpa" in code:
        code = code.replace(
            "return student.cgpa >= company.min_cgpa",
            "return student.cgpa > company.min_cgpa"
        )
        save_code_to_disk(code)


def revert_mutation():
    code = get_current_code()
    if "return student.cgpa > company.min_cgpa" in code:
        code = code.replace(
            "return student.cgpa > company.min_cgpa",
            "return student.cgpa >= company.min_cgpa"
        )
        save_code_to_disk(code)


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


# Custom styling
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
    .code-card {
        background: #1e293b;
        border: 1px solid #334155;
        border-radius: 10px;
        padding: 16px;
        margin-bottom: 16px;
    }
    .diff-box {
        background: #0f172a;
        border: 1px solid #3b82f6;
        border-radius: 8px;
        padding: 12px;
        font-family: monospace;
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
st.sidebar.header("📥 Input & Controls")
current_code = get_current_code()
is_mutated = "return student.cgpa > company.min_cgpa" in current_code

st.sidebar.markdown(f"**Current Code State:** {'🔴 MUTATED (`>` Buggy)' if is_mutated else '🟢 BASELINE (`>=` Clean)'}")

input_mode = st.sidebar.radio(
    "Select Input Method:",
    options=["1. Preset Canonical Scenarios", "2. Interactive Live Code Editor", "3. Paste Custom Git Diff"],
    index=0
)

if input_mode == "1. Preset Canonical Scenarios":
    col_s1, col_s2 = st.sidebar.columns(2)
    with col_s1:
        if st.button("Apply Mutation", width="stretch"):
            apply_mutation()
            st.rerun()
    with col_s2:
        if st.button("Revert Code", width="stretch"):
            revert_mutation()
            st.rerun()

st.sidebar.divider()
st.sidebar.subheader("⚖️ Tri-Signal Weights")
w_dep = st.sidebar.slider("Dependency Weight (w_dep)", 0.0, 1.0, 0.30, 0.05)
w_trace = st.sidebar.slider("Trace Weight (w_trace)", 0.0, 1.0, 0.35, 0.05)
w_llm = st.sidebar.slider("LLM Semantic Weight (w_llm)", 0.0, 1.0, 0.35, 0.05)
budget_limit = st.sidebar.slider("Test Execution Budget", min_value=1, max_value=9, value=3)

# Tab Navigation (Focused 3 Tabs)
tab1, tab2, tab3 = st.tabs([
    "🔍 Tri-Signal Analysis",
    "🧪 Prioritized Regression Suite",
    "📈 Comparative Evaluation"
])

# Process Input based on selected method
change_analyzer = ChangeAnalyzer(repo_root=str(REPO_ROOT))
raw_diff = ""

if input_mode == "1. Preset Canonical Scenarios":
    raw_diff = change_analyzer.get_git_diff(path_filter="examples/placement_portal")
    if not raw_diff.strip():
        if is_mutated:
            raw_diff = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa"""

elif input_mode == "2. Interactive Live Code Editor":
    st.info("✍️ **Live Code Editor:** Modify the code below and click 'Save & Analyze' to run ChangeEcho on your custom modification.")
    edited_code = st.text_area("File: `examples/placement_portal/eligibility.py`", value=current_code, height=180)
    if st.button("💾 Save & Analyze Code"):
        save_code_to_disk(edited_code)
        st.success("Changes saved to disk! Re-analyzing...")
        st.rerun()
    raw_diff = change_analyzer.get_git_diff(path_filter="examples/placement_portal")

elif input_mode == "3. Paste Custom Git Diff":
    st.info("📋 **Paste Custom Git Diff:** Paste any unified Git diff patch below to analyze its change impact.")
    custom_diff_default = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa"""
    raw_diff = st.text_area("Git Diff Input (unified diff format):", value=custom_diff_default, height=160)

# Pipeline Execution
candidate_tests, tracer = discover_tests_and_traces()

# If diff is empty (clean code), provide representation for UI
has_active_diff = bool(raw_diff.strip())
diff_for_analysis = raw_diff if has_active_diff else """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa"""

change_res = change_analyzer.parse_diff(diff_for_analysis if is_mutated or has_active_diff else "")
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
    diff_text=diff_for_analysis if (is_mutated or has_active_diff) else "",
    modified_functions=modified_func_names,
    affected_workflows=affected_callers,
    candidate_tests=candidate_tests
)

custom_config = ChangeEchoConfig(
    weight_dependency=w_dep,
    weight_trace=w_trace,
    weight_llm=w_llm,
    max_test_suite_size=budget_limit
)
selector = TestSelector(config=custom_config)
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
    st.subheader("1. Target Source Code & Change Detection")

    col_code1, col_code2 = st.columns([1, 1])

    with col_code1:
        st.markdown("**📄 Current Source Code (`eligibility.py`):**")
        st.code(current_code, language="python")

    with col_code2:
        if is_mutated or has_active_diff:
            st.markdown("**⚡ Detected Modification (Git Diff):**")
            diff_display = raw_diff.strip() if has_active_diff else """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa"""
            st.code(diff_display, language="diff")

            st.error("🔴 **MUTATION ACTIVE:** Strict inequality `>` excludes students with exact minimum CGPA (7.5).")
            if st.button("↩️ Revert to Clean Baseline (`>=`)", key="revert_btn_inline", width="stretch"):
                revert_mutation()
                st.rerun()
        else:
            st.markdown("**⚡ Modification Status:**")
            st.success("🟢 **CLEAN BASELINE (`>=`):** No uncommitted bugs. All tests passing.")
            st.info("To test ChangeEcho's regression detection, introduce the boundary mutation:")
            if st.button("🔴 Apply Boundary Mutation (`>=` to `>`)", key="apply_btn_inline", width="stretch"):
                apply_mutation()
                st.rerun()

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
        st.dataframe(pd.DataFrame(trace_data), width="stretch", hide_index=True)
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
        if st.button("🔄 Re-Execute Tests", width="stretch"):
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

    st.dataframe(pd.DataFrame(table_rows), width="stretch", hide_index=True)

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
    known_regression_text = st.text_input(
        "Known regression test names (comma-separated)",
        help="Use test IDs confirmed to pass on the baseline and fail on the changed code. Leave blank for observed failures only.",
    )
    known_regression_tests = {
        name.strip() for name in known_regression_text.split(",") if name.strip()
    }
    unknown_regression_tests = known_regression_tests.difference(candidate_tests)
    if unknown_regression_tests:
        st.error(
            "Unknown regression test names: "
            + ", ".join(sorted(unknown_regression_tests)[:10])
        )
        known_regression_tests.difference_update(unknown_regression_tests)
    col_t3_head, col_t3_btn = st.columns([3, 1])
    with col_t3_head:
        st.subheader("📊 Comparative Benchmark: ChangeEcho vs Baselines")
    with col_t3_btn:
        if st.button("🔄 Re-Run Benchmark", width="stretch"):
            evaluator = Evaluator(test_runner=runner, test_selector=selector)
            st.session_state["eval_report"] = evaluator.run_comparative_experiment(
                candidate_tests=candidate_tests,
                dep_scores=test_dep_scores,
                trace_scores=trace_scores,
                llm_scores=llm_res.test_semantic_scores,
                test_file_path=test_file_path,
                known_regression_tests=known_regression_tests,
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
            known_regression_tests=known_regression_tests,
            budget_limit=budget_limit
        )

    eval_report = st.session_state["eval_report"]

    bench_data = []
    for name, m in eval_report.approaches.items():
        bench_data.append({
            "Approach": name,
            "Tests Executed": m.tests_executed,
            "Observed Failures": m.observed_failure_count,
            "Known Regressions Caught": (
                m.regressions_detected if m.regressions_detected is not None else "N/A"
            ),
            "Detection Rate (%)": (
                f"{m.detection_rate_pct}%" if m.detection_rate_pct is not None else "N/A"
            ),
            "Detection Efficiency": (
                m.detection_efficiency if m.detection_efficiency is not None else "N/A"
            ),
            "Execution Time (s)": m.execution_time_seconds
        })

    bench_df = pd.DataFrame(bench_data)
    st.table(bench_df)

    if eval_report.ground_truth_available:
        st.subheader("Detection Efficiency Comparison (Regressions per Test Execution)")
        chart_df = pd.DataFrame({
            "Approach": [d["Approach"] for d in bench_data],
            "Efficiency (Regressions / Test)": [d["Detection Efficiency"] for d in bench_data]
        }).set_index("Approach")
        st.bar_chart(chart_df)

    if eval_report.winner_approach:
        st.success(f"🏆 **Verified winner: {eval_report.winner_approach}**")
    elif not eval_report.ground_truth_available:
        st.info("No winner declared: provide known regression test IDs to measure detection rate.")
    else:
        st.info("No clear winner: the verified results are tied or no regressions were detected.")
