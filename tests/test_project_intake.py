import base64
import io
import json
import subprocess
import zipfile
from types import SimpleNamespace

import pytest

from src.project_intake import IntakeError, ProjectIntake
from src.sandbox_pytest_plugin import ChangeEchoTracePlugin
import dashboard.project_api as project_api
from dashboard.project_api import _run_sandboxed_tests, analyze_project


def test_sandbox_metadata_is_parsed_when_inline_with_pytest_progress():
    output = (
        "F                                                                        [100%]"
        'CHANGEECHO_RESULT={"results":{"tests/test_sample.py::test_sample":"FAILED"},'
        '"traces":{"tests/test_sample.py::test_sample":["sample"]}}\n'
    )

    payload = project_api._extract_sandbox_metadata(output)

    assert payload == {
        "results": {"tests/test_sample.py::test_sample": "FAILED"},
        "traces": {"tests/test_sample.py::test_sample": ["sample"]},
    }


def test_sandbox_plugin_records_passed_failed_and_skipped_tests():
    plugin = ChangeEchoTracePlugin()

    plugin.pytest_runtest_logreport(
        SimpleNamespace(nodeid="test_pass", when="call", failed=False, passed=True, skipped=False)
    )
    plugin.pytest_runtest_logreport(
        SimpleNamespace(nodeid="test_fail", when="call", failed=True, passed=False, skipped=False)
    )
    plugin.pytest_runtest_logreport(
        SimpleNamespace(nodeid="test_skip", when="setup", failed=False, passed=False, skipped=True)
    )

    assert plugin.test_results == {
        "test_pass": "PASSED",
        "test_fail": "FAILED",
        "test_skip": "SKIPPED",
    }


def test_sandbox_run_returns_per_test_statuses_and_counts(monkeypatch):
    monkeypatch.setenv("CHANGEECHO_SANDBOX_IMAGE", "changeecho-pytest:latest")
    monkeypatch.setattr(project_api.shutil, "which", lambda _: "docker")
    results = {
        "tests/test_sample.py::test_pass": "PASSED",
        "tests/test_sample.py::test_fail": "FAILED",
        "tests/test_sample.py::test_skip": "SKIPPED",
    }
    selected = list(results)

    def fake_docker_info(command, **options):
        assert command[0] == "docker"
        assert options["timeout"] == 15
        return subprocess.CompletedProcess(command, 0, "27.0", "")

    monkeypatch.setattr(project_api.subprocess, "run", fake_docker_info)

    class FakeProcess:
        stdout = io.StringIO(
            "CHANGEECHO_RESULT="
            + json.dumps({"results": results, "traces": {}})
            + "\n"
        )

        def wait(self, timeout):
            assert timeout == 120
            return 1

    def fake_popen(command, **options):
        assert command[-len(selected):] == selected
        assert options["text"]
        return FakeProcess()

    monkeypatch.setattr(project_api.subprocess, "Popen", fake_popen)
    intake = ProjectIntake()
    context = intake.from_zips(
        make_zip({"tests/test_sample.py": "def test_sample():\n    pass\n"}),
        diff_text="diff --git a/app.py b/app.py\n",
    )
    context.test_locations = {name: name for name in selected}

    response = _run_sandboxed_tests(context, selected)

    assert response["status"] == "failed"
    assert response["results"] == results
    assert response["counts"] == {
        "passed": 1,
        "failed": 1,
        "skipped": 1,
        "not_reported": 0,
    }
    assert response["test_count"] == 3
    intake.get(context.session_id).temp_dir.cleanup()


def make_zip(files):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return base64.b64encode(output.getvalue()).decode("ascii")


def test_two_project_archives_generate_git_diff():
    intake = ProjectIntake()
    context = intake.from_zips(
        make_zip({"portal/app.py": "def eligible(score):\n    return score > 7.5\n"}),
        baseline_zip_base64=make_zip({"portal/app.py": "def eligible(score):\n    return score >= 7.5\n"}),
    )

    assert "diff --git a/app.py b/app.py" in context.diff_text
    assert "-    return score >= 7.5" in context.diff_text
    assert "+    return score > 7.5" in context.diff_text
    intake.get(context.session_id).temp_dir.cleanup()


def test_zip_path_traversal_is_rejected():
    intake = ProjectIntake()

    with pytest.raises(IntakeError, match="unsafe file path"):
        intake.from_zips(
            make_zip({"../outside.py": "print('unsafe')"}),
            diff_text="diff --git a/a.py b/a.py\n",
        )


def test_diff_path_traversal_is_rejected():
    intake = ProjectIntake()
    unsafe_diff = """diff --git a/../../outside.py b/../../outside.py
--- a/../../outside.py
+++ b/../../outside.py
@@ -1,1 +1,1 @@
-old()
+new()
"""

    with pytest.raises(IntakeError, match="outside the supplied project"):
        intake.from_zips(make_zip({"app.py": "def app():\n    return 1\n"}), diff_text=unsafe_diff)


def test_github_url_and_ref_validation():
    assert ProjectIntake._parse_github_url("https://github.com/team/project.git") == (
        "team",
        "project",
    )
    with pytest.raises(IntakeError):
        ProjectIntake._parse_github_url("https://example.com/team/project")
    with pytest.raises(IntakeError):
        ProjectIntake._validate_ref("--upload-pack=bad", "base")


def test_project_analysis_finds_callers_and_tests_without_importing_code():
    intake = ProjectIntake()
    context = intake.from_zips(
        make_zip(
            {
                "portal/eligibility.py": "def is_eligible(score):\n    return score > 7.5\n",
                "portal/workflows.py": "from eligibility import is_eligible\n\ndef submit_application(score):\n    return is_eligible(score)\n",
                "portal/notifications.py": "from workflows import submit_application\n\ndef apply_and_notify(score):\n    return submit_application(score)\n",
                "portal/tests/test_eligibility.py": "def test_exact_threshold():\n    raise RuntimeError('must not execute')\n",
            }
        ),
        baseline_zip_base64=make_zip(
            {
                "portal/eligibility.py": "def is_eligible(score):\n    return score >= 7.5\n",
                "portal/workflows.py": "from eligibility import is_eligible\n\ndef submit_application(score):\n    return is_eligible(score)\n",
                "portal/notifications.py": "from workflows import submit_application\n\ndef apply_and_notify(score):\n    return submit_application(score)\n",
                "portal/tests/test_eligibility.py": "def test_exact_threshold():\n    raise RuntimeError('must not execute')\n",
            }
        ),
    )

    report = analyze_project(context)

    assert context.latest_report == report
    context.owner_user_id = "test-user"
    project_api.project_intake.contexts[context.session_id] = context
    request = SimpleNamespace(state=SimpleNamespace(user={"user_id": "test-user"}))
    assert project_api.get_project_report(context.session_id, request) == report
    project_api.project_intake.contexts.pop(context.session_id)
    assert report["modified_functions"][0]["name"] == "is_eligible"
    assert "submit_application" in report["affected_workflows"], report["dependency_graph"]
    impact_map = report["dependency_graph"]["impact_map"]
    nodes = {node["name"]: node for node in impact_map["nodes"]}
    assert nodes["is_eligible"]["role"] == "modified"
    assert nodes["apply_and_notify"]["role"] == "workflow"
    assert {"source": "is_eligible", "target": "submit_application"} in impact_map["edges"]
    assert {"source": "submit_application", "target": "apply_and_notify"} in impact_map["edges"]
    risk = report["risks"][0]
    assert risk["function"] == "is_eligible"
    assert risk["what_changed"] and risk["what_might_break"] and risk["why_it_could_break"]
    assert risk["affected_workflows"] == ["apply_and_notify"]
    assert risk["tests_to_run"][0]["name"] == "tests/test_eligibility.py::test_exact_threshold"
    assert report["tests_found"] == 1
    assert report["trace_count"] == 0
    assert report["llm_reasoning"]["suggested_test_cases"]
    assert report["project_comparison"]["baseline_name"]
    assert report["project_comparison"]["sync_actions"]
    assert "sync" in " ".join(report["project_comparison"]["sync_actions"]).lower()
    assert report["test_verification"]["execution_observed"] is False
    assert report["release_risk"]["status"] == "UNVERIFIED"
    intake.get(context.session_id).temp_dir.cleanup()


def test_generated_test_proposals_require_approval_and_run_via_sandbox(monkeypatch):
    monkeypatch.setenv("CHANGEECHO_SANDBOX_IMAGE", "changeecho-pytest:latest")
    files = {
        "placement/__init__.py": "",
        "placement/eligibility.py": (
            "def is_eligible(student, company):\n"
            "    return student['cgpa'] > company['min_cgpa']\n"
        ),
        "placement/applications.py": (
            "from placement.eligibility import is_eligible\n"
            "def submit_application(student, company):\n"
            "    return is_eligible(student, company)\n"
        ),
        "tests/test_eligibility.py": (
            "from placement.eligibility import is_eligible\n"
            "def test_cgpa_equal_to_minimum_is_eligible():\n"
            "    assert is_eligible({'cgpa': 7.5}, {'min_cgpa': 7.5}) is True\n"
        ),
    }
    intake = ProjectIntake()
    context = intake.from_zips(
        make_zip(files),
        baseline_zip_base64=make_zip({
            **files,
            "placement/eligibility.py": (
                "def is_eligible(student, company):\n"
                "    return student['cgpa'] >= company['min_cgpa']\n"
            ),
        }),
    )
    context.owner_user_id = "test-user"
    project_api.project_intake.contexts[context.session_id] = context
    report = analyze_project(context)
    assert report["proposed_tests"]
    proposal = next(item for item in report["proposed_tests"] if "exact_cutoff" in item["test_name"])
    assert proposal["status"] == "PROPOSED"
    assert proposal["inputs"] == {"student_cgpa": 7.5, "company_min_cgpa": 7.5}

    request = SimpleNamespace(state=SimpleNamespace(user={"user_id": "test-user"}))
    with pytest.raises(project_api.HTTPException) as error:
        project_api.run_test_proposals(
            project_api.RunTestProposalsRequest(
                session_id=context.session_id,
                proposal_ids=[proposal["test_id"]],
            ),
            request,
        )
    assert error.value.status_code == 409

    project_api.decide_test_proposal(
        project_api.TestProposalDecisionRequest(
            session_id=context.session_id,
            proposal_id=proposal["test_id"],
            decision="APPROVED",
        ),
        request,
    )
    analyze_project(context)
    proposal = next(
        item for item in context.latest_report["proposed_tests"] if item["test_id"] == proposal["test_id"]
    )
    assert proposal["status"] == "APPROVED"

    def fake_sandbox_runner(project_context, selected_tests):
        assert len(selected_tests) == 1
        generated_node = selected_tests[0]
        generated_path = project_context.project_root / generated_node.split("::", 1)[0]
        assert generated_path.is_file()
        assert "test_generated_exact_cutoff_boundary" in generated_path.read_text(encoding="utf-8")
        return {
            "status": "failed",
            "message": "Tests ran inside the network-disabled Docker sandbox.",
            "results": {generated_node: "FAILED"},
            "counts": {"passed": 0, "failed": 1, "skipped": 0, "not_reported": 0},
            "test_count": 1,
        }

    monkeypatch.setattr(project_api, "_run_sandboxed_tests", fake_sandbox_runner)
    result = project_api.run_test_proposals(
        project_api.RunTestProposalsRequest(
            session_id=context.session_id,
            proposal_ids=[proposal["test_id"]],
        ),
        request,
    )

    assert result["status"] == "failed"
    stored = next(
        item for item in context.latest_report["proposed_tests"] if item["test_id"] == proposal["test_id"]
    )
    assert stored["status"] == "EXECUTED"
    assert stored["execution_result"]["status"] == "FAILED"
    assert not list((context.project_root / "tests").glob("test_changeecho_generated_*.py"))
    project_api.project_intake.contexts.pop(context.session_id)
    intake.get(context.session_id).temp_dir.cleanup()


@pytest.mark.parametrize(
    ("baseline_source", "modified_source", "diff_text", "category", "expected_code"),
    [
        (
            "def can_apply(score):\n    return score >= 7.5\n",
            "def can_apply(score):\n    return score > 7.5\n",
            "diff --git a/portal/policy.py b/portal/policy.py\n"
            "--- a/portal/policy.py\n+++ b/portal/policy.py\n"
            "@@ -1,2 +1,2 @@\n def can_apply(score):\n"
            "-    return score >= 7.5\n+    return score > 7.5\n",
            "BOUNDARY_CHECK",
            "assert can_apply(score=score) is True",
        ),
        (
            "def is_active():\n    return True\n",
            "def is_active():\n    return False\n",
            "diff --git a/portal/policy.py b/portal/policy.py\n"
            "--- a/portal/policy.py\n+++ b/portal/policy.py\n"
            "@@ -1,2 +1,2 @@\n def is_active():\n"
            "-    return True\n+    return False\n",
            "RETURN_CONTRACT",
            "assert is_active() == True",
        ),
        (
            "def is_allowed(user):\n"
            "    if not user['active']:\n"
            "        return False\n"
            "    return True\n",
            "def is_allowed(user):\n    return True\n",
            "diff --git a/portal/policy.py b/portal/policy.py\n"
            "--- a/portal/policy.py\n+++ b/portal/policy.py\n"
            "@@ -1,4 +1,2 @@\n def is_allowed(user):\n"
            "-    if not user['active']:\n"
            "-        return False\n"
            "-    return True\n+    return True\n",
            "GUARD_CONDITION",
            "assert is_allowed(user) == False",
        ),
        (
            "def is_allowed(user):\n"
            "    if not user['active']:\n"
            "        return False\n"
            "    return True\n",
            "def is_allowed(user):\n"
            "    if user['active']:\n"
            "        return False\n"
            "    return True\n",
            "diff --git a/portal/policy.py b/portal/policy.py\n"
            "--- a/portal/policy.py\n+++ b/portal/policy.py\n"
            "@@ -1,4 +1,4 @@\n def is_allowed(user):\n"
            "-    if not user['active']:\n+    if user['active']:\n"
            "        return False\n    return True\n",
            "GUARD_CONDITION",
            "assert is_allowed(user) == False",
        ),
    ],
)
def test_generated_proposals_cover_supported_change_shapes(
    tmp_path,
    baseline_source,
    modified_source,
    diff_text,
    category,
    expected_code,
):
    module_path = tmp_path / "portal" / "policy.py"
    module_path.parent.mkdir()
    module_path.write_text(modified_source, encoding="utf-8")
    context = SimpleNamespace(project_root=tmp_path, diff_text=diff_text)
    change_result = SimpleNamespace(
        modified_files=["portal/policy.py"],
        modified_functions=[
            SimpleNamespace(function_name=next(
                line.split("(")[0].removeprefix("def ")
                for line in modified_source.splitlines()
                if line.startswith("def ")
            ), file_path="portal/policy.py")
        ],
    )

    proposals = project_api._generate_test_proposals(context, change_result, {"nodes": []})

    assert len(proposals) == 1
    assert proposals[0]["category"] == category
    assert expected_code in proposals[0]["code"]
    assert proposals[0]["status"] == "PROPOSED"


def test_reanalysis_uses_collected_traces_for_indirect_callers():
    intake = ProjectIntake()
    files = {
        "eligibility.py": "def is_eligible(score):\n    return score >= 7\n",
        "workflow.py": (
            "from eligibility import is_eligible\n\n"
            "def submit_application(score):\n"
            "    return is_eligible(score)\n"
        ),
        "tests/test_workflow.py": "def test_workflow():\n    assert True\n",
    }
    context = intake.from_zips(
        make_zip(files),
        diff_text=(
            "diff --git a/eligibility.py b/eligibility.py\n"
            "--- a/eligibility.py\n"
            "+++ b/eligibility.py\n"
            "@@ -1,2 +1,2 @@\n"
            "-    return score > 7\n"
            "+    return score >= 7\n"
        ),
    )
    test_name = "tests/test_workflow.py::test_workflow"
    context.traces[test_name] = ["submit_application"]

    report = analyze_project(context)
    selected = next(item for item in report["selected_tests"] if item["test_name"] == test_name)

    assert selected["score_trace"] == 0.556
    assert report["trace_count"] == 1
    intake.get(context.session_id).temp_dir.cleanup()


def test_project_tests_are_not_run_on_host_without_sandbox(monkeypatch):
    monkeypatch.delenv("CHANGEECHO_SANDBOX_IMAGE", raising=False)
    intake = ProjectIntake()
    context = intake.from_zips(
        make_zip({"tests/test_sample.py": "def test_sample():\n    assert True\n"}),
        diff_text="diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1,1 +1,1 @@\n-old\n+new\n",
    )

    result = _run_sandboxed_tests(context, list(context.test_locations))

    assert result["status"] == "unavailable"
    assert "not run on the host" in result["message"]
    intake.get(context.session_id).temp_dir.cleanup()


def test_baseline_comparison_identifies_pass_to_fail_regressions(monkeypatch):
    intake = ProjectIntake()
    baseline_files = {
        "placement/eligibility.py": "def is_eligible(student, company):\n    return student['cgpa'] >= company['min_cgpa']\n",
        "tests/test_eligibility.py": (
            "from placement.eligibility import is_eligible\n"
            "def test_exact_cutoff():\n"
            "    assert is_eligible({'cgpa': 7.5}, {'min_cgpa': 7.5}) is True\n"
        ),
    }
    modified_files = {
        **baseline_files,
        "placement/eligibility.py": "def is_eligible(student, company):\n    return student['cgpa'] > company['min_cgpa']\n",
    }
    context = intake.from_zips(make_zip(modified_files), baseline_zip_base64=make_zip(baseline_files))
    context.owner_user_id = "test-user"
    project_api.project_intake.contexts[context.session_id] = context
    report = analyze_project(context)
    test_name = report["selected_tests"][0]["test_name"]
    request = SimpleNamespace(state=SimpleNamespace(user={"user_id": "test-user"}))
    runs = []

    def fake_sandbox_runner(
        project_context,
        selected_tests,
        project_root=None,
        available_tests=None,
        persist_traces=True,
        container_suffix="",
    ):
        runs.append((project_root, selected_tests, persist_traces, container_suffix))
        is_baseline = project_root == project_context.baseline_root
        return {
            "status": "completed" if is_baseline else "failed",
            "message": "sandbox ran",
            "results": {name: "PASSED" if is_baseline else "FAILED" for name in selected_tests},
            "counts": {"passed": int(is_baseline), "failed": int(not is_baseline), "skipped": 0, "not_reported": 0},
            "traces": {} if is_baseline else {test_name: ["is_eligible"]},
        }

    monkeypatch.setattr(project_api, "_run_sandboxed_tests", fake_sandbox_runner)
    result = project_api.compare_project_tests(
        project_api.ProjectCompareTestsRequest(session_id=context.session_id, test_names=[test_name]),
        request,
    )

    assert [run[0] for run in runs] == [context.baseline_root, context.project_root]
    assert all(run[1] == [test_name] for run in runs)
    assert [run[2:] for run in runs] == [(False, "baseline"), (True, "modified")]
    assert result["confirmed_regressions"] == 1
    assert result["comparisons"] == [{
        "test_name": test_name,
        "baseline_status": "PASSED",
        "modified_status": "FAILED",
        "classification": "CONFIRMED_REGRESSION",
    }]
    assert context.latest_report["test_comparison"]["confirmed_regressions"] == 1
    assert context.latest_report["test_verification"]["counts"]["CONFIRMED_REGRESSION"] == 1
    assert context.latest_report["release_risk"]["status"] == "CONFIRMED_REGRESSIONS"
    project_api.project_intake.contexts.pop(context.session_id)
    intake.get(context.session_id).temp_dir.cleanup()


def test_selection_benchmark_derives_ground_truth_from_both_project_runs(monkeypatch):
    baseline_files = {
        "eligibility.py": "def eligible(score):\n    return score >= 7\n",
        "tests/test_rules.py": (
            "from eligibility import eligible\n"
            "def test_exact_boundary():\n"
            "    assert eligible(7)\n"
            "def test_above_boundary():\n"
            "    assert eligible(8)\n"
        ),
    }
    modified_files = {
        **baseline_files,
        "eligibility.py": "def eligible(score):\n    return score > 7\n",
        "tests/test_added.py": "def test_added_failure():\n    assert False\n",
    }
    intake = ProjectIntake()
    context = intake.from_zips(
        make_zip(modified_files),
        baseline_zip_base64=make_zip(baseline_files),
    )
    context.owner_user_id = "test-user"
    project_api.project_intake.contexts[context.session_id] = context
    analyze_project(context, budget=2)
    test_names = list(context.latest_report["candidate_tests"])
    runs = []

    def fake_sandbox_runner(
        project_context,
        selected_tests,
        project_root=None,
        available_tests=None,
        persist_traces=True,
        container_suffix="",
    ):
        is_baseline = project_root == project_context.baseline_root
        runs.append((is_baseline, list(selected_tests), persist_traces))
        results = {
            name: (
                "FAILED"
                if not is_baseline and (
                    name.endswith("::test_exact_boundary")
                    or name.endswith("::test_added_failure")
                )
                else "PASSED"
            )
            for name in selected_tests
        }
        return {
            "status": "failed" if "FAILED" in results.values() else "completed",
            "results": results,
            "duration_seconds": 0.1,
        }

    monkeypatch.setattr(project_api, "_run_sandboxed_tests", fake_sandbox_runner)
    request = SimpleNamespace(
        state=SimpleNamespace(user={"user_id": "test-user"}),
    )
    result = project_api.evaluate_project_selection(
        project_api.ProjectSelectionBenchmarkRequest(
            session_id=context.session_id,
            budget=2,
        ),
        request,
    )

    baseline_tests, _ = project_api.discover_tests_and_syntax_issues(context.baseline_root)
    common_tests = [name for name in test_names if name in baseline_tests]
    assert runs == [
        (True, common_tests, False),
        (False, test_names, False),
    ]
    assert result["known_regression_count"] == 1
    assert result["known_regressions"] == [
        "tests/test_rules.py::test_exact_boundary",
    ]
    comparisons = {item["test_name"]: item for item in result["comparisons"]}
    assert comparisons["tests/test_rules.py::test_exact_boundary"]["classification"] == "CONFIRMED_REGRESSION"
    assert result["ground_truth_available"] is True
    assert result["modified_only_failures"] == [
        "tests/test_added.py::test_added_failure",
    ]
    assert context.latest_report["selection_benchmark"] == result
    project_api.project_intake.contexts.pop(context.session_id)
    intake.get(context.session_id).temp_dir.cleanup()


def test_approved_generated_proposals_compare_baseline_and_modified(monkeypatch):
    monkeypatch.setenv("CHANGEECHO_SANDBOX_IMAGE", "changeecho-pytest:latest")
    files = {
        "placement/__init__.py": "",
        "placement/eligibility.py": (
            "def is_eligible(student, company):\n"
            "    return student['cgpa'] > company['min_cgpa']\n"
        ),
    }
    baseline_files = {
        **files,
        "placement/eligibility.py": (
            "def is_eligible(student, company):\n"
            "    return student['cgpa'] >= company['min_cgpa']\n"
        ),
    }
    intake = ProjectIntake()
    context = intake.from_zips(
        make_zip(files),
        baseline_zip_base64=make_zip(baseline_files),
    )
    context.owner_user_id = "test-user"
    project_api.project_intake.contexts[context.session_id] = context
    report = analyze_project(context)
    proposal = report["proposed_tests"][0]
    request = SimpleNamespace(state=SimpleNamespace(user={"user_id": "test-user"}))
    project_api.decide_test_proposal(
        project_api.TestProposalDecisionRequest(
            session_id=context.session_id,
            proposal_id=proposal["test_id"],
            decision="APPROVED",
        ),
        request,
    )
    proposal["status"] = "EXECUTED"

    runs = []

    def fake_sandbox_runner(
        project_context,
        selected_tests,
        project_root=None,
        available_tests=None,
        persist_traces=True,
        container_suffix="",
    ):
        runs.append((project_root, selected_tests, persist_traces, container_suffix))
        assert len(selected_tests) == 1
        generated_path = project_root / selected_tests[0].split("::", 1)[0]
        assert generated_path.is_file()
        is_baseline = project_root == project_context.baseline_root
        status = "PASSED" if is_baseline else "FAILED"
        return {
            "status": "completed" if is_baseline else "failed",
            "message": "sandbox ran",
            "results": {selected_tests[0]: status},
            "counts": {
                "passed": int(is_baseline),
                "failed": int(not is_baseline),
                "skipped": 0,
                "not_reported": 0,
            },
            "duration_seconds": 0.1,
        }

    monkeypatch.setattr(project_api, "_run_sandboxed_tests", fake_sandbox_runner)
    result = project_api.compare_test_proposals(
        project_api.CompareTestProposalsRequest(
            session_id=context.session_id,
            proposal_ids=[proposal["test_id"]],
        ),
        request,
    )

    assert [run[0] for run in runs] == [context.baseline_root, context.project_root]
    assert [run[2:] for run in runs] == [
        (False, "proposal-baseline"),
        (False, "proposal-modified"),
    ]
    assert result["confirmed_regressions"] == 1
    assert result["comparisons"] == [{
        "proposal_id": proposal["test_id"],
        "test_name": proposal["test_name"],
        "baseline_status": "PASSED",
        "modified_status": "FAILED",
        "classification": "CONFIRMED_REGRESSION",
    }]
    stored_proposal = context.latest_report["proposed_tests"][0]
    assert stored_proposal["status"] == "EXECUTED"
    assert stored_proposal["comparison_result"]["classification"] == "CONFIRMED_REGRESSION"
    assert context.latest_report["proposal_comparison"] == result
    assert context.latest_report["test_verification"]["counts"]["CONFIRMED_REGRESSION"] == 1
    assert context.latest_report["release_risk"]["status"] == "CONFIRMED_REGRESSIONS"
    assert not list((context.baseline_root / "tests").glob("test_changeecho_generated_*.py"))
    assert not list((context.project_root / "tests").glob("test_changeecho_generated_*.py"))
    project_api.project_intake.contexts.pop(context.session_id)
    intake.get(context.session_id).temp_dir.cleanup()


def test_docker_daemon_failure_includes_cli_diagnostic(monkeypatch):
    monkeypatch.setenv("CHANGEECHO_SANDBOX_IMAGE", "changeecho-pytest:latest")
    monkeypatch.setattr(project_api.shutil, "which", lambda _: "docker")

    def failed_docker_info(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 1, "", "error during connect: pipe unavailable")

    monkeypatch.setattr(project_api.subprocess, "run", failed_docker_info)
    intake = ProjectIntake()
    context = intake.from_zips(
        make_zip({"tests/test_sample.py": "def test_sample():\n    assert True\n"}),
        diff_text="diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1,1 +1,1 @@\n-old\n+new\n",
    )
    context.test_locations["tests/test_sample.py::test_sample"] = "tests/test_sample.py::test_sample"

    result = _run_sandboxed_tests(context, ["tests/test_sample.py::test_sample"])

    assert result["status"] == "unavailable"
    assert "error during connect: pipe unavailable" in result["message"]
    intake.get(context.session_id).temp_dir.cleanup()


def test_docker_daemon_timeout_has_actionable_message(monkeypatch):
    monkeypatch.setenv("CHANGEECHO_SANDBOX_IMAGE", "changeecho-pytest:latest")
    monkeypatch.setattr(project_api.shutil, "which", lambda _: "docker")

    def timed_out_docker_info(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    monkeypatch.setattr(project_api.subprocess, "run", timed_out_docker_info)
    intake = ProjectIntake()
    context = intake.from_zips(
        make_zip({"tests/test_sample.py": "def test_sample():\n    assert True\n"}),
        diff_text="diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1,1 +1,1 @@\n-old\n+new\n",
    )
    context.test_locations["tests/test_sample.py::test_sample"] = "tests/test_sample.py::test_sample"

    result = _run_sandboxed_tests(context, ["tests/test_sample.py::test_sample"])

    assert result["status"] == "unavailable"
    assert "timed out after 15 seconds" in result["message"]
    intake.get(context.session_id).temp_dir.cleanup()