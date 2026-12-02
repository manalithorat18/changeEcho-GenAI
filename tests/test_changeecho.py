"""
Unit test suite verifying ChangeEcho's core signal analyzers and fusion engine.
"""
import pytest
from src.change_analyzer import ChangeAnalyzer
from src.dependency_analyzer import DependencyAnalyzer
from src.test_selector import TestSelector
from src.trace_analyzer import ExecutionTracer


def test_change_analyzer_operator_mutation():
    analyzer = ChangeAnalyzer()
    diff_text = """
diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa
"""
    result = analyzer.parse_diff(diff_text)
    assert len(result.modified_functions) > 0
    func = result.modified_functions[0]
    assert func.function_name == "is_eligible"
    assert func.is_boundary_change is True
    assert ">=" in func.operator_mutation


def test_dependency_analyzer_call_graph(tmp_path):
    analyzer = DependencyAnalyzer(root_dir="examples/placement_portal")
    analyzer.build_call_graph()
    impact = analyzer.compute_impact(["is_eligible"])

    # submit_application and get_eligible_students call is_eligible
    assert "submit_application" in impact.affected_functions
    assert "get_eligible_students" in impact.affected_functions
    # update_student_profile does NOT call is_eligible
    assert "update_student_profile" not in impact.affected_functions


def test_trace_analyzer_runtime_capture():
    from examples.placement_portal.models import Student, Company
    from examples.placement_portal.eligibility import is_eligible

    tracer = ExecutionTracer(target_module_prefix="examples")
    company = Company(id="C1", name="Corp", min_cgpa=7.0)
    student = Student(id="S1", name="Sam", cgpa=8.0)

    def dummy_test():
        is_eligible(student, company)

    tracer.trace_test_function("dummy_test", dummy_test)
    assert "is_eligible" in tracer.matrix.test_traces["dummy_test"]


def test_tri_signal_fusion_prioritization():
    selector = TestSelector()
    candidates = [
        "test_exact_cgpa_boundary",
        "test_application_submission_boundary",
        "test_update_student_profile"
    ]
    dep_scores = {
        "test_exact_cgpa_boundary": 1.0,
        "test_application_submission_boundary": 0.6,
        "test_update_student_profile": 0.0
    }
    trace_scores = {
        "test_exact_cgpa_boundary": 1.0,
        "test_application_submission_boundary": 0.8,
        "test_update_student_profile": 0.0
    }
    llm_scores = {
        "test_exact_cgpa_boundary": 0.98,
        "test_application_submission_boundary": 0.75,
        "test_update_student_profile": 0.05
    }

    res = selector.fuse_and_select(candidates, dep_scores, trace_scores, llm_scores)
    selected_names = [t.test_name for t in res.selected_tests]

    # test_exact_cgpa_boundary must be ranked #1
    assert selected_names[0] == "test_exact_cgpa_boundary"
    # test_update_student_profile has near-zero scores and shouldn't be top
    assert selected_names[-1] != "test_exact_cgpa_boundary"


def test_tri_signal_selection_keeps_high_relevance_tests_without_traces():
    selector = TestSelector()
    candidates = [
        "test_exact_cgpa_boundary",
        "test_application_submission",
        "test_recruiter_listing",
        "test_update_student_profile",
    ]
    semantic_scores = {
        "test_exact_cgpa_boundary": 0.98,
        "test_application_submission": 0.88,
        "test_recruiter_listing": 0.88,
        "test_update_student_profile": 0.05,
    }

    result = selector.fuse_and_select(candidates, {}, {}, semantic_scores, budget_limit=3)

    assert [test.test_name for test in result.selected_tests] == [
        "test_exact_cgpa_boundary",
        "test_application_submission",
        "test_recruiter_listing",
    ]
    assert [test.rank for test in result.selected_tests] == [1, 2, 3]
