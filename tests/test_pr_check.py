from types import SimpleNamespace

import pytest

from dashboard import project_api
from scripts import changeecho_pr_check


def test_commit_archive_rejects_non_commit_reference():
    with pytest.raises(ValueError, match="full Git commit IDs"):
        changeecho_pr_check._commit_archive("main; echo unsafe")


def test_run_check_fails_for_modified_only_test_failures(monkeypatch, tmp_path):
    cleaned = []
    context = SimpleNamespace(
        session_id="pr-check-test",
        project_name="example",
        owner_user_id=None,
        temp_dir=SimpleNamespace(cleanup=lambda: cleaned.append(True)),
    )
    benchmark = {
        "status": "completed",
        "message": "Completed comparison.",
        "known_regression_count": 0,
        "modified_only_failures": ["tests/test_added.py::test_added_failure"],
        "approaches": [],
    }
    summary_path = tmp_path / "summary.md"
    monkeypatch.setenv("CHANGEECHO_SANDBOX_IMAGE", "changeecho-tests:latest")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))
    monkeypatch.setattr(changeecho_pr_check, "_commit_archive", lambda _commit: b"archive")
    monkeypatch.setattr(
        project_api.project_intake,
        "from_zips",
        lambda *_args, **_kwargs: context,
    )
    monkeypatch.setattr(
        project_api,
        "analyze_project",
        lambda *_args, **_kwargs: {
            "candidate_tests": ["tests/test_added.py::test_added_failure"],
            "modified_functions": [],
            "selected_tests": [],
        },
    )
    monkeypatch.setattr(project_api, "evaluate_project_selection", lambda *_args: benchmark)

    output_path = tmp_path / "report.json"
    result = changeecho_pr_check.run_check("a" * 40, "b" * 40, 5, output_path)

    assert result == 1
    assert cleaned == [True]
    assert "Modified-only failing tests: 1" in summary_path.read_text(encoding="utf-8")
