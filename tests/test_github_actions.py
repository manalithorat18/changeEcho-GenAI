import base64
import io
import json
import time
import zipfile
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from dashboard import github_actions, project_api


def _result_artifact(request_id):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "result.json",
            json.dumps({
                "request_id": request_id,
                "status": "completed",
                "result": {"status": "completed", "counts": {"passed": 1}},
            }),
        )
    return buffer.getvalue()


def _source_archive(source):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("public-project/pkg/app.py", source)
    return buffer.getvalue()


def test_github_intake_keeps_refs_for_later_actions_dispatch(monkeypatch):
    archives = {
        "main": _source_archive("value = 0\n"),
        "feature": _source_archive("value = 1\n"),
    }
    monkeypatch.setattr(
        project_api.project_intake,
        "_download_github_archive",
        lambda owner, repository, ref: archives[ref],
    )

    context = project_api.project_intake.from_github(
        "https://github.com/example/public-project",
        "main",
        "feature",
    )

    try:
        assert context.github_repository_url == "https://github.com/example/public-project"
        assert context.github_base_ref == "main"
        assert context.github_head_ref == "feature"
    finally:
        project_api.project_intake.contexts.pop(context.session_id, None)
        context.temp_dir.cleanup()


def test_run_job_matches_new_dispatch_without_nonexistent_timestamp_field(monkeypatch):
    context = SimpleNamespace(
        github_repository_url="https://github.com/example/public-project",
        github_base_ref="main",
        github_head_ref="feature",
    )
    dispatched = {}

    def fake_request(url, token, method="GET", body=None):
        assert token == "test-token"
        if method == "POST":
            dispatched.update(body["inputs"])
            return 204, b""
        if "/runs?" in url:
            return 200, json.dumps({
                "workflow_runs": [{
                    "display_title": f"ChangeEcho remote test {dispatched['request_id']}",
                    "status": "completed",
                    "conclusion": "success",
                    "id": 42,
                    "html_url": "https://github.com/example/changeecho/actions/runs/42",
                }],
            }).encode()
        if url.endswith("/runs/42/artifacts"):
            return 200, json.dumps({
                "artifacts": [{
                    "name": f"changeecho-result-{dispatched['request_id']}",
                    "expired": False,
                    "archive_download_url": "https://api.github.com/artifact/42",
                }],
            }).encode()
        raise AssertionError(f"Unexpected GitHub Actions API URL: {url}")

    monkeypatch.setenv("CHANGEECHO_GITHUB_ACTIONS_TOKEN", "test-token")
    monkeypatch.setattr(github_actions, "_request", fake_request)
    monkeypatch.setattr(
        github_actions,
        "_download_artifact",
        lambda url, token: _result_artifact(dispatched["request_id"]),
    )

    result = github_actions.run_job(context, "run-tests", {"test_names": ["tests/test_sample.py::test_it"]})

    assert result["status"] == "completed"
    assert result["result"]["counts"]["passed"] == 1
    assert result["github_actions_url"].endswith("/42")
    assert dispatched["repository_url"] == context.github_repository_url
    assert dispatched["base_ref"] == "main"
    assert dispatched["head_ref"] == "feature"
    assert "test-token" not in json.dumps(dispatched)


def test_run_lookup_accepts_github_workflow_name_field():
    title = "ChangeEcho remote test request-id"
    run = {"name": title, "id": 42}

    assert github_actions._find_workflow_run([run], title) is run


def test_action_job_status_is_only_visible_to_owning_user(monkeypatch):
    job = {
        "job_id": "job-1",
        "session_id": "session-1",
        "owner_user_id": "owner",
        "status": "running",
    }
    monkeypatch.setitem(project_api.github_action_jobs, "job-1", job)

    owner_request = SimpleNamespace(state=SimpleNamespace(user={"user_id": "owner"}))
    other_request = SimpleNamespace(state=SimpleNamespace(user={"user_id": "other"}))

    assert project_api.get_github_action_job("job-1", owner_request)["status"] == "running"
    with pytest.raises(HTTPException) as exc_info:
        project_api.get_github_action_job("job-1", other_request)
    assert exc_info.value.status_code == 404


def test_render_does_not_execute_zip_projects(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    context = SimpleNamespace(source="ZIP upload")

    result = project_api._run_sandboxed_tests(context, [])

    assert result["status"] == "unavailable"
    assert "ZIP uploads are not executed" in result["message"]


def test_run_tests_dispatches_async_job_for_configured_public_github_context(monkeypatch):
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w") as archive:
        archive.writestr("pkg/app.py", "value = 1\n")
    diff_text = (
        "diff --git a/pkg/app.py b/pkg/app.py\n"
        "--- a/pkg/app.py\n"
        "+++ b/pkg/app.py\n"
        "@@ -1 +1 @@\n"
        "-value = 0\n"
        "+value = 1\n"
    )
    context = project_api.project_intake.from_zips(
        base64.b64encode(archive_buffer.getvalue()).decode("ascii"),
        diff_text=diff_text,
    )
    context.owner_user_id = "owner"
    context.github_repository_url = "https://github.com/example/public-project"
    context.github_base_ref = "main"
    context.github_head_ref = "feature"
    monkeypatch.setenv("CHANGEECHO_GITHUB_ACTIONS_TOKEN", "test-token")

    def fake_run_job(dispatched_context, operation, payload):
        assert dispatched_context is context
        assert operation == "run-tests"
        assert payload["test_names"] == ["tests/test_app.py::test_value"]
        return {
            "status": "completed",
            "result": {"status": "completed", "counts": {"passed": 1}},
            "traces": {},
            "lines": {},
            "report": {},
            "github_actions_url": "https://github.com/example/changeecho/actions/runs/42",
        }

    monkeypatch.setattr(github_actions, "run_job", fake_run_job)
    http_request = SimpleNamespace(state=SimpleNamespace(user={"user_id": "owner"}))
    try:
        response = project_api.run_project_tests(
            project_api.ProjectRunTestsRequest(
                session_id=context.session_id,
                test_names=["tests/test_app.py::test_value"],
            ),
            http_request,
        )
        assert response.status_code == 202
        job_id = json.loads(response.body)["job_id"]

        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            job = project_api.get_github_action_job(job_id, http_request)
            if job["status"] in {"completed", "failed"}:
                break
            time.sleep(0.01)

        assert job["status"] == "completed"
        assert job["result"]["counts"]["passed"] == 1
        assert job["github_actions_url"].endswith("/42")
    finally:
        project_api.project_intake.contexts.pop(context.session_id, None)
        context.temp_dir.cleanup()
