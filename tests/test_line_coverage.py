"""Line-level coverage in the dashboard: plugin, payload handling, scoring, endpoint."""
import base64
import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import dashboard.project_api as project_api
from dashboard.project_api import _clean_line_payload, _run_sandboxed_tests, analyze_project
from src.coverage_signal import changed_lines_from_diff, line_scores
from src.project_intake import ProjectIntake

REPO = Path(__file__).resolve().parents[1]


def make_zip(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return base64.b64encode(out.getvalue()).decode("ascii")


RULES_OLD = 'def classify(score):\n    if score > 7.5:\n        return "high"\n    return "low"\n'
RULES_NEW = 'def classify(score):\n    if score > 7.5:\n        return "HIGH"\n    return "low"\n'
TESTS = "from pkg.rules import classify\n\ndef test_high():\n    assert classify(9)\n\ndef test_low():\n    assert classify(1)\n"


def project_context():
    return ProjectIntake().from_zips(
        make_zip({"pkg/rules.py": RULES_NEW, "tests/test_rules.py": TESTS}),
        baseline_zip_base64=make_zip({"pkg/rules.py": RULES_OLD, "tests/test_rules.py": TESTS}),
    )


# ---- diff -> changed lines ------------------------------------------------------------
DIFF_REPLACE = "diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n@@ -10,4 +10,5 @@\n a\n-b\n+B\n+B2\n c\n d\n"
DIFF_INSERT = "diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n@@ -5,2 +5,3 @@\n x\n+NEW\n y\n"
DIFF_DELETE = "diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n@@ -5,3 +5,2 @@\n x\n-gone\n y\n"


def test_changed_lines_old_and_new_side():
    assert changed_lines_from_diff(DIFF_REPLACE, "old") == {"m.py": {11}}
    assert changed_lines_from_diff(DIFF_REPLACE, "new") == {"m.py": {11, 12}}
    assert changed_lines_from_diff(DIFF_INSERT, "old") == {"m.py": {5, 6}}     # anchored on both neighbours
    assert changed_lines_from_diff(DIFF_INSERT, "new") == {"m.py": {6}}
    assert changed_lines_from_diff(DIFF_DELETE, "old") == {"m.py": {6}}
    assert changed_lines_from_diff(DIFF_DELETE, "new") == {"m.py": {6}}
    with pytest.raises(ValueError):
        changed_lines_from_diff(DIFF_DELETE, "middle")


def test_changed_lines_survive_line_shifts_between_hunks():
    diff = (
        "diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n"
        "@@ -1,1 +1,3 @@\n a\n+ins1\n+ins2\n"
        "@@ -20,2 +22,2 @@\n ctx\n-old\n+new\n"
    )
    assert changed_lines_from_diff(diff, "old")["m.py"] >= {20 + 1}
    assert 23 in changed_lines_from_diff(diff, "new")["m.py"]      # 20 + 2 shifted lines + 1


def test_line_scores_core():
    lines = {"a": {"m.py": [[1, 5]]}, "b": {"m.py": [[8, 9]]}}
    out = line_scores(lines, {"m.py": {3}}, ["a", "b", "c"], {"a": 1.0, "b": 1.0, "c": 1.0})
    assert out == {"a": 1.0, "b": 0.5, "c": 0.5}


# ---- the sandbox plugin, run for real (workspace redirected to a temp dir) ---------------
def test_sandbox_plugin_records_function_traces_and_executed_lines(tmp_path):
    ws = tmp_path.resolve()
    (ws / "pkg").mkdir()
    (ws / "tests").mkdir()
    (ws / "pkg" / "__init__.py").write_text("")
    (ws / "pkg" / "rules.py").write_text(RULES_NEW)
    (ws / "tests" / "test_rules.py").write_text(TESTS)
    env = dict(os.environ, CHANGEECHO_WORKSPACE=str(ws), PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join([str(ws), str(REPO / "src")]))
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "sandbox_pytest_plugin"],
        cwd=ws, env=env, capture_output=True, text=True, timeout=120,
    )
    marker = [l for l in proc.stdout.splitlines() if "CHANGEECHO_RESULT=" in l][0]
    payload = json.loads(marker[marker.index("CHANGEECHO_RESULT=") + len("CHANGEECHO_RESULT="):])
    assert payload["results"] == {"tests/test_rules.py::test_high": "PASSED", "tests/test_rules.py::test_low": "PASSED"}
    assert "classify" in payload["traces"]["tests/test_rules.py::test_high"]          # unchanged v1 format
    covered = lambda test, line: any(a <= line <= b for a, b in payload["lines"][test].get("pkg/rules.py", []))
    assert covered("tests/test_rules.py::test_high", 3) and not covered("tests/test_rules.py::test_low", 3)
    assert covered("tests/test_rules.py::test_low", 4) and not covered("tests/test_rules.py::test_high", 4)
    assert all("tests/" not in f for per in payload["lines"].values() for f in per)    # test files never recorded


# ---- payload hygiene ------------------------------------------------------------------------
def test_clean_line_payload_drops_malformed_entries():
    raw = {
        "t1": {"a.py": [[1, 3], [5, 5]], "b.py": "nope", 7: [[1, 2]]},
        "t2": ["not a dict"],
        3: {},
        "t3": {"a.py": [[1], [1, "x"], [True, 2], [4, 6]]},
    }
    assert _clean_line_payload(raw) == {"t1": {"a.py": [[1, 3], [5, 5]]}, "t3": {"a.py": [[4, 6]]}}
    assert _clean_line_payload(None) == {}


def test_large_result_line_is_not_lost_to_output_truncation_and_runs_merge(monkeypatch):
    monkeypatch.setenv("CHANGEECHO_SANDBOX_IMAGE", "changeecho-pytest:latest")
    monkeypatch.setattr(project_api.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(project_api.subprocess, "run",
                        lambda command, **kw: subprocess.CompletedProcess(command, 0, "27.0", ""))
    names = [f"tests/test_big.py::test_{i}" for i in range(400)]
    payload = {
        "results": {n: "PASSED" for n in names},
        "traces": {n: ["f"] for n in names},
        "lines": {n: {"pkg/mod.py": [[1, 4], [9, 12], [20, 25]]} for n in names},
    }
    text = "." * 30000 + "\n" + "CHANGEECHO_RESULT=" + json.dumps(payload) + "\n"
    assert len(text) > 40000                                   # far beyond the 12k/6k display window

    class FakeProcess:
        stdout = io.StringIO(text)

        def wait(self, timeout):
            return 0

    monkeypatch.setattr(project_api.subprocess, "Popen", lambda command, **kw: FakeProcess())
    context = project_context()
    context.test_locations = {n: n for n in names}
    context.traces = {"tests/test_old.py::test_kept": ["g"]}                   # from an earlier run
    context.lines = {"tests/test_old.py::test_kept": {"pkg/mod.py": [[1, 1]]}}

    result = _run_sandboxed_tests(context, names)

    assert result["status"] == "completed" and result["counts"]["passed"] == 400
    assert len(context.lines) == 401 and len(context.traces) == 401            # merged, nothing dropped
    assert context.lines[names[0]]["pkg/mod.py"] == [[1, 4], [9, 12], [20, 25]]
    assert "[output truncated]" in result["output"]


# ---- scoring in analyze_project --------------------------------------------------------------
def test_analysis_prefers_tests_that_executed_the_changed_line():
    context = project_context()
    both = {"tests/test_rules.py::test_high": ["classify"], "tests/test_rules.py::test_low": ["classify"]}
    context.traces = dict(both)

    before = analyze_project(context, budget=5)
    assert {t["test_name"]: t["score_trace"] for t in before["selected_tests"]} == \
        {"tests/test_rules.py::test_high": 1.0, "tests/test_rules.py::test_low": 1.0}      # function-level can't tell
    assert before["coverage_signal"]["mode"] == "function"

    # The diff changes line 3 (`return "HIGH"`): only test_high executed it on the modified tree.
    context.lines = {
        "tests/test_rules.py::test_high": {"pkg/rules.py": [[1, 3]]},
        "tests/test_rules.py::test_low": {"pkg/rules.py": [[1, 2], [4, 4]]},
    }
    after = analyze_project(context, budget=5)

    scores = {t["test_name"]: t["score_trace"] for t in after["selected_tests"]}
    assert scores["tests/test_rules.py::test_high"] == 1.0
    assert scores.get("tests/test_rules.py::test_low", 0.5) == 0.5
    assert after["selected_tests"][0]["test_name"] == "tests/test_rules.py::test_high"
    assert after["coverage_signal"] == {
        "mode": "line", "tests_with_function_traces": 2, "tests_with_line_coverage": 2, "tests_total": 2,
    }


def test_analysis_without_any_coverage_reports_mode_none():
    context = project_context()
    report = analyze_project(context, budget=5)
    assert report["coverage_signal"]["mode"] == "none"
    assert report["trace_count"] == 0


def test_partial_trace_coverage_is_flagged():
    context = project_context()
    context.traces = {"tests/test_rules.py::test_high": ["classify"]}
    report = analyze_project(context, budget=5)
    assert any("1 of 2 tests" in w and "Collect coverage" in w for w in report["warnings"])


# ---- endpoint --------------------------------------------------------------------------------
def _request():
    return SimpleNamespace(state=SimpleNamespace(user={"user_id": "u1"}))


def test_collect_coverage_endpoint_runs_whole_suite_and_updates_message(monkeypatch):
    context = project_context()
    analyze_project(context)                                      # discovers tests
    context.owner_user_id = "u1"
    project_api.project_intake.contexts[context.session_id] = context
    seen = {}

    def fake_sandbox(ctx, selected, **kw):
        seen["selected"] = selected
        ctx.lines.update({selected[0]: {"pkg/rules.py": [[1, 3]]}})
        return {"status": "completed", "results": {}, "counts": {}, "message": "ok"}

    monkeypatch.setattr(project_api, "_run_sandboxed_tests", fake_sandbox)
    try:
        out = project_api.collect_project_coverage(project_api.ProjectSessionRequest(session_id=context.session_id), _request())
    finally:
        project_api.project_intake.contexts.pop(context.session_id, None)
    assert seen["selected"] == sorted(context.test_locations) and len(seen["selected"]) == 2
    assert out["coverage"] == {"tests_run": 2, "tests_with_line_coverage": 1, "truncated": False}
    assert out["batches"] == 1 and out["test_count"] == 2
    assert "Run the analysis again" in out["message"]


def test_collect_coverage_endpoint_requires_tests_and_ownership(monkeypatch):
    ctx = ProjectIntake().from_zips(make_zip({"pkg/a.py": "x = 1\n"}), diff_text="diff --git a/pkg/a.py b/pkg/a.py\n")
    ctx.owner_user_id = "u1"
    project_api.project_intake.contexts[ctx.session_id] = ctx
    try:
        with pytest.raises(HTTPException) as no_tests:
            project_api.collect_project_coverage(project_api.ProjectSessionRequest(session_id=ctx.session_id), _request())
        assert no_tests.value.status_code == 400
        stranger = SimpleNamespace(state=SimpleNamespace(user={"user_id": "someone-else"}))
        with pytest.raises(HTTPException) as foreign:
            project_api.collect_project_coverage(project_api.ProjectSessionRequest(session_id=ctx.session_id), stranger)
        assert foreign.value.status_code == 404
    finally:
        project_api.project_intake.contexts.pop(ctx.session_id, None)


def test_line_numbers_shifted_by_earlier_insertions_use_the_new_side():
    """Two header lines are inserted above the edit, so old line 3 is new line 5. Coverage recorded on
    the modified tree must be matched against *new-side* numbers, or the wrong test looks relevant."""
    shifted = "# header 1\n# header 2\n" + RULES_NEW
    context = ProjectIntake().from_zips(
        make_zip({"pkg/rules.py": shifted, "tests/test_rules.py": TESTS}),
        baseline_zip_base64=make_zip({"pkg/rules.py": RULES_OLD, "tests/test_rules.py": TESTS}),
    )
    context.traces = {"tests/test_rules.py::test_high": ["classify"], "tests/test_rules.py::test_low": ["classify"]}
    context.lines = {                                         # modified-tree coverage: `return "HIGH"` is line 5
        "tests/test_rules.py::test_high": {"pkg/rules.py": [[3, 5]]},
        "tests/test_rules.py::test_low": {"pkg/rules.py": [[3, 4], [6, 6]]},
    }
    report = analyze_project(context, budget=5)
    scores = {t["test_name"]: t["score_trace"] for t in report["selected_tests"]}
    assert scores["tests/test_rules.py::test_high"] == 1.0
    assert scores.get("tests/test_rules.py::test_low", 0.5) == 0.5


# ---- through the real FastAPI app: auth, routing, ownership, serialization -----------------------
def test_collect_coverage_over_http_requires_login_ownership_and_reports_unavailable_sandbox(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from dashboard.server import app

    monkeypatch.setenv("CHANGEECHO_AUTH_DB_PATH", str(tmp_path / "accounts.sqlite3"))
    monkeypatch.delenv("CHANGEECHO_SANDBOX_IMAGE", raising=False)
    with TestClient(app) as anonymous:
        assert anonymous.post("/api/project/collect-coverage", json={"session_id": "x"}).status_code == 401

    with TestClient(app) as owner, TestClient(app) as stranger:
        created = owner.post("/api/auth/signup", json={"email": "own@example.com", "password": "changeecho-pass"})
        stranger.post("/api/auth/signup", json={"email": "oth@example.com", "password": "changeecho-pass"})
        context = project_context()
        analyze_project(context)
        context.owner_user_id = created.json()["user"]["user_id"]
        project_api.project_intake.contexts[context.session_id] = context
        try:
            body = {"session_id": context.session_id}
            ok = owner.post("/api/project/collect-coverage", json=body)
            assert ok.status_code == 200
            assert ok.json()["status"] == "unavailable"          # no sandbox image: nothing runs on the host
            assert "not run on the host" in ok.json()["message"]
            assert stranger.post("/api/project/collect-coverage", json=body).status_code == 404
            assert owner.post("/api/project/collect-coverage", json={}).status_code == 422
        finally:
            project_api.project_intake.contexts.pop(context.session_id, None)


# ---- batching for large suites -------------------------------------------------------------------
def _context_with_many_tests(n):
    ctx = ProjectIntake().from_zips(make_zip({"pkg/a.py": "x = 1\n"}), diff_text="diff --git a/pkg/a.py b/pkg/a.py\n")
    ctx.test_locations = {f"tests/test_m.py::test_{i:04d}": "" for i in range(n)}
    ctx.owner_user_id = "u1"
    project_api.project_intake.contexts[ctx.session_id] = ctx
    return ctx


def _call_collect(ctx):
    try:
        return project_api.collect_project_coverage(project_api.ProjectSessionRequest(session_id=ctx.session_id), _request())
    finally:
        project_api.project_intake.contexts.pop(ctx.session_id, None)


def test_collect_coverage_batches_large_suites_and_merges_results(monkeypatch):
    ctx = _context_with_many_tests(250)
    calls = []

    def fake(context, selected, **kw):
        calls.append((len(selected), kw.get("container_suffix")))
        for n in selected:
            context.lines[n] = {"pkg/a.py": [[1, 1]]}
        statuses = {n: ("FAILED" if n.endswith("0007") else "PASSED") for n in selected}
        return {"status": "failed" if any(v == "FAILED" for v in statuses.values()) else "completed",
                "results": statuses, "counts": {"passed": sum(v == "PASSED" for v in statuses.values()),
                                                "failed": sum(v == "FAILED" for v in statuses.values())},
                "duration_seconds": 1.5}

    monkeypatch.setattr(project_api, "_run_sandboxed_tests", fake)
    out = _call_collect(ctx)
    assert calls == [(100, "cov1"), (100, "cov2"), (50, "cov3")]               # distinct container per batch
    assert out["batches"] == 3 and out["test_count"] == 250
    assert out["counts"] == {"passed": 249, "failed": 1, "skipped": 0, "not_reported": 0}
    assert out["status"] == "failed" and out["duration_seconds"] == 4.5
    assert len(out["results"]) == 250
    assert out["coverage"] == {"tests_run": 250, "tests_with_line_coverage": 250, "truncated": False}
    assert "3 sandbox runs" in out["message"]


def test_collect_coverage_caps_suite_size_and_reports_truncation(monkeypatch):
    ctx = _context_with_many_tests(1200)
    seen = []
    monkeypatch.setattr(project_api, "_run_sandboxed_tests",
                        lambda c, sel, **kw: seen.append(len(sel)) or {"status": "completed", "results": {}, "counts": {}})
    out = _call_collect(ctx)
    assert sum(seen) == 1000 and len(seen) == 10
    assert out["coverage"]["truncated"] is True and "first 1000 of 1200" in out["message"]


def test_collect_coverage_stops_cleanly_when_sandbox_goes_away(monkeypatch):
    ctx = _context_with_many_tests(250)
    state = {"n": 0}

    def fake(context, selected, **kw):
        state["n"] += 1
        if state["n"] == 2:
            return {"status": "timeout", "message": "Sandbox test run exceeded 120 seconds and was stopped."}
        for n in selected:
            context.lines[n] = {"pkg/a.py": [[1, 1]]}
        return {"status": "completed", "results": {}, "counts": {}}

    monkeypatch.setattr(project_api, "_run_sandboxed_tests", fake)
    out = _call_collect(ctx)
    assert state["n"] == 2                                                    # no further batches after the failure
    assert out["status"] == "timeout" and out["message"].startswith("Stopped after 1 of 3 batches")
    assert out["coverage"]["tests_with_line_coverage"] == 100                 # what was collected is kept


def test_collect_coverage_first_batch_unavailable_passes_status_through(monkeypatch):
    ctx = _context_with_many_tests(5)
    monkeypatch.setattr(project_api, "_run_sandboxed_tests",
                        lambda c, sel, **kw: {"status": "unavailable", "message": "Docker is not installed"})
    assert _call_collect(ctx) == {"status": "unavailable", "message": "Docker is not installed"}
