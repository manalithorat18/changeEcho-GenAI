"""Analyze a pull request by comparing its full test suite with the base revision."""

from __future__ import annotations

import argparse
import base64
import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("GOOGLE_API_KEY", None)

from dashboard import project_api  # noqa: E402
from src.project_intake import IntakeError  # noqa: E402


def _commit_archive(commit: str) -> bytes:
    if not re.fullmatch(r"[0-9a-fA-F]{40,64}", commit):
        raise ValueError("Base and head must be full Git commit IDs.")
    result = subprocess.run(
        ["git", "archive", "--format=zip", commit.lower()],
        cwd=REPO_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return result.stdout


def _write_step_summary(benchmark: Dict, path: Optional[str]) -> None:
    if not path:
        return
    approaches = benchmark.get("approaches", [])
    lines = [
        "## ChangeEcho pull request analysis",
        "",
        benchmark.get("message", "The analysis did not complete."),
        "",
    ]
    if benchmark.get("status") == "completed":
        lines.extend([
            f"- Tests compared: {benchmark.get('comparable_test_count', 0)}",
            f"- Confirmed regressions: {benchmark.get('known_regression_count', 0)}",
            f"- Modified-only failing tests: {len(benchmark.get('modified_only_failures', []))}",
            f"- Selector winner: {benchmark.get('winner') or 'No unique winner'}",
            "",
            "| Selector | Tests selected | Confirmed regressions caught | Recall |",
            "| --- | ---: | ---: | ---: |",
        ])
        for approach in approaches:
            recall = approach.get("detection_rate_pct")
            recall_text = f"{recall}%" if recall is not None else "N/A"
            lines.append(
                f"| {approach['name']} | {approach['tests_selected']} | "
                f"{approach['regressions_detected']} | {recall_text} |"
            )
        failed_only = benchmark.get("modified_only_failures", [])
        if failed_only:
            lines.extend(["", "New tests failing on the modified revision:"])
            lines.extend(
                f"- <code>{html.escape(name.replace(chr(10), ' ').replace(chr(13), ' '))}</code>"
                for name in failed_only
            )
    with open(path, "a", encoding="utf-8") as summary:
        summary.write("\n".join(lines) + "\n")


def run_check(base_commit: str, head_commit: str, budget: int, output_path: Path) -> int:
    if not os.environ.get("CHANGEECHO_SANDBOX_IMAGE"):
        raise ValueError("Set CHANGEECHO_SANDBOX_IMAGE to a trusted test image before running the PR check.")

    context = None
    benchmark: Dict = {
        "status": "incomplete",
        "message": "Analysis did not complete.",
    }
    try:
        context = project_api.project_intake.from_zips(
            base64.b64encode(_commit_archive(head_commit)).decode("ascii"),
            baseline_zip_base64=base64.b64encode(_commit_archive(base_commit)).decode("ascii"),
        )
        context.owner_user_id = "github-actions"
        try:
            report = project_api.analyze_project(context, budget=budget)
        except project_api.HTTPException as exc:
            benchmark = {
                "status": "incomplete",
                "message": str(exc.detail),
            }
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(
                json.dumps({
                    "base_commit": base_commit,
                    "head_commit": head_commit,
                    "project_name": context.project_name,
                    "benchmark": benchmark,
                }, indent=2),
                encoding="utf-8",
            )
            _write_step_summary(benchmark, os.environ.get("GITHUB_STEP_SUMMARY"))
            print(benchmark["message"], file=sys.stderr)
            return 2
        if not report["candidate_tests"]:
            raise ValueError("The pull request contains no discoverable Python tests to compare.")

        request = project_api.ProjectSelectionBenchmarkRequest(
            session_id=context.session_id,
            budget=budget,
        )
        http_request = SimpleNamespace(
            state=SimpleNamespace(user={"user_id": context.owner_user_id}),
        )
        try:
            benchmark = project_api.evaluate_project_selection(request, http_request)
        except project_api.HTTPException as exc:
            benchmark = {
                "status": "incomplete",
                "message": str(exc.detail),
            }
        result = {
            "base_commit": base_commit,
            "head_commit": head_commit,
            "project_name": context.project_name,
            "modified_functions": report["modified_functions"],
            "selected_tests": report["selected_tests"],
            "benchmark": benchmark,
        }
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        _write_step_summary(benchmark, os.environ.get("GITHUB_STEP_SUMMARY"))

        if benchmark.get("status") != "completed":
            print(benchmark.get("message", "The full-suite comparison did not complete."), file=sys.stderr)
            return 2
        regressions = benchmark.get("known_regression_count", 0)
        modified_only_failures = benchmark.get("modified_only_failures", [])
        if regressions or modified_only_failures:
            print(
                f"ChangeEcho found {regressions} confirmed regression(s) and "
                f"{len(modified_only_failures)} modified-only failing test(s).",
                file=sys.stderr,
            )
            return 1
        print("ChangeEcho found no confirmed regressions or modified-only failing tests.")
        return 0
    finally:
        if context is not None:
            project_api.project_intake.contexts.pop(context.session_id, None)
            context.temp_dir.cleanup()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Full base commit SHA")
    parser.add_argument("--head", required=True, help="Full pull-request head commit SHA")
    parser.add_argument("--budget", type=int, default=5, choices=range(1, 51))
    parser.add_argument("--output", type=Path, default=Path("changeecho-pr-report.json"))
    args = parser.parse_args(argv)
    try:
        return run_check(args.base, args.head, args.budget, args.output)
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace") if exc.stderr else str(exc)
        print(f"ChangeEcho PR analysis failed: {detail}", file=sys.stderr)
        return 2
    except (IntakeError, ValueError) as exc:
        print(f"ChangeEcho PR analysis failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
