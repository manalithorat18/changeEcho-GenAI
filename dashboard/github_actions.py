"""Dispatch test jobs to the public-repository GitHub Actions runner."""

from __future__ import annotations

import io
import json
import os
import re
import time
import uuid
import zipfile
from typing import Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from src.project_intake import ProjectContext


DEFAULT_ACTIONS_REPOSITORY = "manalithorat18/changeEcho-GenAI"
WORKFLOW_FILE = "changeecho-public-tests.yml"
MAX_INPUT_CHARS = 50000
MAX_ARTIFACT_BYTES = 20 * 1024 * 1024
MAX_RESULT_BYTES = 50 * 1024 * 1024
RUN_TIMEOUT_SECONDS = 1500
POLL_INTERVAL_SECONDS = 3


class GitHubActionsError(RuntimeError):
    """A public-repository test job could not be dispatched or collected."""


def is_configured(context: ProjectContext) -> bool:
    return bool(
        context.github_repository_url
        and context.github_base_ref
        and context.github_head_ref
        and os.environ.get("CHANGEECHO_GITHUB_ACTIONS_TOKEN")
    )


def _actions_repository() -> str:
    repository = os.environ.get("CHANGEECHO_GITHUB_ACTIONS_REPOSITORY", DEFAULT_ACTIONS_REPOSITORY)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise GitHubActionsError("CHANGEECHO_GITHUB_ACTIONS_REPOSITORY must be owner/repository.")
    return repository


def _request(
    url: str,
    token: str,
    method: str = "GET",
    body: Optional[Dict] = None,
) -> Tuple[int, bytes]:
    encoded_body = json.dumps(body).encode("utf-8") if body is not None else None
    request = Request(
        url,
        data=encoded_body,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ChangeEcho/1.0",
            "Cache-Control": "no-cache",
            **({"Content-Type": "application/json"} if encoded_body is not None else {}),
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            return response.status, response.read(MAX_ARTIFACT_BYTES + 1)
    except HTTPError as exc:
        detail = exc.read(2000).decode("utf-8", errors="replace")
        raise GitHubActionsError(
            f"GitHub Actions API returned HTTP {exc.code}: {detail or exc.reason}"
        ) from exc
    except (URLError, TimeoutError) as exc:
        raise GitHubActionsError(f"Could not reach the GitHub Actions API: {exc}") from exc


def _download_artifact(url: str, token: str) -> bytes:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "api.github.com":
        raise GitHubActionsError("GitHub returned an unexpected artifact URL.")
    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "ChangeEcho/1.0",
        },
    )
    no_redirect = build_opener(_NoRedirectHandler)
    try:
        with no_redirect.open(request, timeout=20) as response:
            data = response.read(MAX_ARTIFACT_BYTES + 1)
    except HTTPError as exc:
        if exc.code not in {302, 307}:
            detail = exc.read(2000).decode("utf-8", errors="replace")
            raise GitHubActionsError(
                f"Could not download the GitHub Actions artifact (HTTP {exc.code}): {detail or exc.reason}"
            ) from exc
        download_url = exc.headers.get("Location", "")
        target = urlsplit(download_url)
        if (
            target.scheme != "https"
            or not target.hostname
            or not (
                target.hostname.endswith(".blob.core.windows.net")
                or target.hostname.endswith(".amazonaws.com")
            )
        ):
            raise GitHubActionsError("GitHub returned an invalid artifact download URL.")
        try:
            with urlopen(Request(download_url, headers={"User-Agent": "ChangeEcho/1.0"}), timeout=30) as response:
                data = response.read(MAX_ARTIFACT_BYTES + 1)
        except (HTTPError, URLError, TimeoutError) as download_exc:
            raise GitHubActionsError(f"Could not download the GitHub Actions artifact: {download_exc}") from download_exc
    except (URLError, TimeoutError) as exc:
        raise GitHubActionsError(f"Could not reach GitHub to download the artifact: {exc}") from exc

    if len(data) > MAX_ARTIFACT_BYTES:
        raise GitHubActionsError("The GitHub Actions artifact exceeded the download size limit.")
    return data


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _find_workflow_run(runs: List[Dict], display_title: str) -> Optional[Dict]:
    return next(
        (
            item for item in runs
            if isinstance(item, dict)
            and display_title in {item.get("display_title"), item.get("name")}
        ),
        None,
    )


def _result_from_artifact(data: bytes, request_id: str) -> Dict:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = [item for item in archive.infolist() if item.filename == "result.json"]
            if len(members) != 1 or members[0].file_size > MAX_RESULT_BYTES:
                raise GitHubActionsError("The GitHub Actions artifact has no valid result file.")
            result = json.loads(archive.read(members[0]).decode("utf-8"))
    except (zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GitHubActionsError("The GitHub Actions artifact contains an invalid result file.") from exc
    if not isinstance(result, dict) or result.get("request_id") != request_id:
        raise GitHubActionsError("The GitHub Actions result did not match the requested job.")
    return result


def run_job(context: ProjectContext, operation: str, payload: Dict) -> Dict:
    """Dispatch a job and wait for its result artifact."""
    token = os.environ.get("CHANGEECHO_GITHUB_ACTIONS_TOKEN", "")
    if not token:
        raise GitHubActionsError("Set CHANGEECHO_GITHUB_ACTIONS_TOKEN to enable hosted tests for public GitHub projects.")
    if not context.github_repository_url or not context.github_base_ref or not context.github_head_ref:
        raise GitHubActionsError("This analysis does not contain public GitHub repository refs.")
    if operation not in {
        "run-tests",
        "collect-coverage",
        "compare-tests",
        "evaluate-selection",
        "run-test-proposals",
        "compare-test-proposals",
    }:
        raise GitHubActionsError("This GitHub Actions operation is not supported.")

    payload_json = json.dumps(payload, separators=(",", ":"))
    if len(payload_json) > MAX_INPUT_CHARS:
        raise GitHubActionsError("The request is too large to send through GitHub Actions.")

    repository = _actions_repository()
    owner, name = repository.split("/", 1)
    api_root = f"https://api.github.com/repos/{owner}/{name}"
    ref = os.environ.get("CHANGEECHO_GITHUB_ACTIONS_REF", "main")
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,128}", ref):
        raise GitHubActionsError("CHANGEECHO_GITHUB_ACTIONS_REF is not a valid Git ref.")
    request_id = uuid.uuid4().hex
    display_title = f"ChangeEcho remote test {request_id}"
    workflow_url = f"{api_root}/actions/workflows/{quote(WORKFLOW_FILE, safe='')}/dispatches"
    inputs = {
        "request_id": request_id,
        "repository_url": context.github_repository_url,
        "base_ref": context.github_base_ref,
        "head_ref": context.github_head_ref,
        "operation": operation,
        "payload_json": payload_json,
    }
    _request(workflow_url, token, method="POST", body={"ref": ref, "inputs": inputs})

    deadline = time.monotonic() + RUN_TIMEOUT_SECONDS
    run = None
    runs_url = f"{api_root}/actions/workflows/{quote(WORKFLOW_FILE, safe='')}/runs?event=workflow_dispatch&branch={quote(ref, safe='')}&per_page=100"
    while time.monotonic() < deadline:
        _, response = _request(runs_url, token)
        try:
            data = json.loads(response.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GitHubActionsError("GitHub returned an invalid workflow run list.") from exc
        runs = data.get("workflow_runs", []) if isinstance(data, dict) else []
        run = _find_workflow_run(runs, display_title) if isinstance(runs, list) else None
        if run and run.get("status") == "completed":
            break
        time.sleep(POLL_INTERVAL_SECONDS)

    if run is None:
        raise GitHubActionsError("The GitHub Actions run was not found before the request timed out.")
    run_url = run.get("html_url", "")
    if run.get("status") != "completed":
        raise GitHubActionsError(
            f"The GitHub Actions run is still in progress after the wait limit. View it at {run_url}"
        )
    if run.get("conclusion") != "success":
        raise GitHubActionsError(
            f"The GitHub Actions run did not complete successfully. View it at {run_url}"
        )

    _, artifact_response = _request(f"{api_root}/actions/runs/{run['id']}/artifacts", token)
    try:
        artifacts_data = json.loads(artifact_response.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GitHubActionsError("GitHub returned an invalid artifact list.") from exc
    expected_artifact = f"changeecho-result-{request_id}"
    artifacts = artifacts_data.get("artifacts", []) if isinstance(artifacts_data, dict) else []
    artifact = next(
        (item for item in artifacts if item.get("name") == expected_artifact and not item.get("expired")),
        None,
    )
    if not artifact:
        raise GitHubActionsError(f"The GitHub Actions run produced no result artifact. View it at {run_url}")
    result = _result_from_artifact(_download_artifact(artifact["archive_download_url"], token), request_id)
    result["github_actions_url"] = run_url
    return result
