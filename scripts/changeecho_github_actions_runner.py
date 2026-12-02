"""Execute a requested public GitHub project test operation on an Actions runner."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi import HTTPException  # noqa: E402

from dashboard import project_api  # noqa: E402
from src.project_intake import IntakeError  # noqa: E402


RESULT_PATH = Path("result.json")
MAX_PROJECT_REQUIREMENTS_BYTES = 2 * 1024 * 1024
MAX_RESULT_JSON_BYTES = 10 * 1024 * 1024


def _copy_filter(_directory: str, names: List[str]) -> List[str]:
    excluded = {".git", ".env", ".venv", "venv", "__pycache__", "node_modules", ".dockerignore"}
    return [name for name in names if name in excluded]


def _build_test_image(project_root: Path, image_name: str) -> None:
    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError("Docker is not available on the GitHub Actions runner.")

    requirements = project_root / "requirements.txt"
    if requirements.exists() and requirements.stat().st_size > MAX_PROJECT_REQUIREMENTS_BYTES:
        raise RuntimeError("The project's requirements.txt exceeds the 2 MB runner limit.")

    with tempfile.TemporaryDirectory(prefix="changeecho-actions-build-") as directory:
        build_context = Path(directory) / "project"
        shutil.copytree(project_root, build_context, ignore=_copy_filter)
        dockerfile = Path(directory) / "Dockerfile"
        dockerfile.write_text(
            "\n".join([
                "FROM python:3.12-slim",
                "WORKDIR /workspace",
                "COPY . /workspace",
                "RUN python -m pip install --no-cache-dir pytest && "
                "if [ -f requirements.txt ]; then "
                "python -m pip install --no-cache-dir -r requirements.txt; fi",
                "",
            ]),
            encoding="utf-8",
        )
        try:
            process = subprocess.run(
                [
                    docker,
                    "build",
                    "--pull",
                    "--tag",
                    image_name,
                    "--file",
                    str(dockerfile),
                    str(build_context),
                ],
                capture_output=True,
                text=True,
                timeout=900,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Building the test image exceeded 15 minutes.") from exc
        if process.returncode:
            output = (process.stdout + "\n" + process.stderr).strip()
            raise RuntimeError(
                "Could not build a test image from the public project's requirements. "
                + output[-6000:]
            )


def _request_context(context):
    return SimpleNamespace(
        state=SimpleNamespace(user={"user_id": context.owner_user_id}),
    )


def _run_operation(context, operation: str, payload: Dict):
    request_context = _request_context(context)
    session_id = context.session_id

    if operation == "run-tests":
        request = project_api.ProjectRunTestsRequest(
            session_id=session_id,
            test_names=payload.get("test_names", []),
        )
        return project_api.run_project_tests(request, request_context)
    if operation == "collect-coverage":
        request = project_api.ProjectSessionRequest(session_id=session_id)
        return project_api.collect_project_coverage(request, request_context)
    if operation == "compare-tests":
        request = project_api.ProjectCompareTestsRequest(
            session_id=session_id,
            test_names=payload.get("test_names", []),
        )
        return project_api.compare_project_tests(request, request_context)
    if operation == "evaluate-selection":
        request = project_api.ProjectSelectionBenchmarkRequest(
            session_id=session_id,
            budget=payload.get("budget", 5),
        )
        return project_api.evaluate_project_selection(request, request_context)
    if operation in {"run-test-proposals", "compare-test-proposals"}:
        proposals = payload.get("proposals", [])
        if not isinstance(proposals, list):
            raise ValueError("The proposal payload must be a list.")
        if context.latest_report is None:
            raise ValueError("No report is available for proposal execution.")
        context.latest_report["proposed_tests"] = proposals
        request = project_api.RunTestProposalsRequest(
            session_id=session_id,
            proposal_ids=payload.get("proposal_ids", []),
        )
        if operation == "run-test-proposals":
            return project_api.run_test_proposals(request, request_context)
        compare_request = project_api.CompareTestProposalsRequest(
            session_id=session_id,
            proposal_ids=payload.get("proposal_ids", []),
        )
        return project_api.compare_test_proposals(compare_request, request_context)
    raise ValueError("Unsupported GitHub Actions operation.")


def execute(request_id: str, repository_url: str, base_ref: str, head_ref: str, operation: str, payload: Dict):
    if not request_id or not request_id.isalnum() or len(request_id) > 64:
        raise ValueError("Invalid request ID.")

    context = None
    try:
        context = project_api.project_intake.from_github(repository_url, base_ref, head_ref)
        context.owner_user_id = "github-actions"
        image_name = f"changeecho-public:{request_id.lower()}"
        _build_test_image(context.project_root, image_name)
        os.environ["CHANGEECHO_SANDBOX_IMAGE"] = image_name
        os.environ["CHANGEECHO_OFFLINE"] = "1"
        os.environ.pop("CHANGEECHO_GITHUB_ACTIONS_TOKEN", None)
        project_api.analyze_project(context)
        result = _run_operation(context, operation, payload)
        return {
            "request_id": request_id,
            "status": "completed",
            "result": result,
            "traces": context.traces,
            "lines": context.lines,
            "report": {
                key: (context.latest_report or {}).get(key)
                for key in (
                    "test_execution",
                    "test_comparison",
                    "selection_benchmark",
                    "proposal_execution",
                    "proposal_comparison",
                    "proposed_tests",
                )
                if key in (context.latest_report or {})
            },
        }
    except HTTPException as exc:
        return {"request_id": request_id, "status": "error", "message": str(exc.detail)}
    except (IntakeError, RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"request_id": request_id, "status": "error", "message": str(exc)}
    finally:
        if context is not None:
            project_api.project_intake.contexts.pop(context.session_id, None)
            context.temp_dir.cleanup()


def main() -> int:
    request_id = os.environ.get("CHANGEECHO_REQUEST_ID", "")
    try:
        payload = json.loads(os.environ.get("CHANGEECHO_PAYLOAD_JSON", "{}"))
        if not isinstance(payload, dict):
            raise ValueError("The workflow payload must be a JSON object.")
        result = execute(
            request_id=request_id,
            repository_url=os.environ.get("CHANGEECHO_REPOSITORY_URL", ""),
            base_ref=os.environ.get("CHANGEECHO_BASE_REF", ""),
            head_ref=os.environ.get("CHANGEECHO_HEAD_REF", ""),
            operation=os.environ.get("CHANGEECHO_OPERATION", ""),
            payload=payload,
        )
    except (json.JSONDecodeError, ValueError) as exc:
        result = {"request_id": request_id, "status": "error", "message": str(exc)}

    encoded_result = json.dumps(result, indent=2).encode("utf-8")
    if len(encoded_result) > MAX_RESULT_JSON_BYTES:
        encoded_result = json.dumps({
            "request_id": request_id,
            "status": "error",
            "message": "The collected test evidence exceeded the 10 MB transfer limit.",
        }).encode("utf-8")
    RESULT_PATH.write_bytes(encoded_result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
