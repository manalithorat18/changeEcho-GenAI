"""
Test Runner module: Programmatically executes selected tests via pytest,
records pass/fail results, identifies regressions, and tracks execution time.
"""
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class TestResultItem:
    test_name: str
    status: str  # "PASSED", "FAILED", "ERROR"
    duration_seconds: float
    error_message: Optional[str] = None
    is_regression: bool = False


@dataclass
class ExecutionSummary:
    total_tests_run: int = 0
    passed_count: int = 0
    failed_count: int = 0
    total_duration_seconds: float = 0.0
    detected_regressions: List[TestResultItem] = field(default_factory=list)
    results: List[TestResultItem] = field(default_factory=list)


class TestRunner:
    """Executes a list of specified tests and monitors regression failures."""
    __test__ = False

    def __init__(self, repo_root: Optional[str] = None, python_executable: Optional[str] = None):
        self.repo_root = Path(repo_root) if repo_root else Path.cwd()
        self.python_exe = python_executable or self._discover_python()

    def _discover_python(self) -> str:
        """Prefer the project's own virtualenv interpreter, but only one that can run on this OS.

        (A ``.venv`` created on Windows contains ``Scripts/python.exe``, which cannot be
        executed on Linux/macOS; blindly using it made every test run fail with ENOEXEC.)
        """
        candidates = (
            [self.repo_root / ".venv" / "Scripts" / "python.exe"]
            if os.name == "nt"
            else [self.repo_root / ".venv" / "bin" / "python"]
        )
        for cand in candidates:
            if cand.exists() and os.access(cand, os.X_OK):
                return str(cand)
        return sys.executable

    def run_selected_tests(self, test_names: List[str], test_file_path: str) -> ExecutionSummary:
        """
        Executes each selected test individually or via pytest -k filter.
        Running individually guarantees exact timing and isolation per test.
        """
        summary = ExecutionSummary()
        start_all = time.time()

        for test_name in test_names:
            item = self._run_single_test(test_name, test_file_path)
            summary.results.append(item)
            if item.status == "PASSED":
                summary.passed_count += 1
            else:
                summary.failed_count += 1
                if item.is_regression:
                    summary.detected_regressions.append(item)

        summary.total_tests_run = len(test_names)
        summary.total_duration_seconds = round(time.time() - start_all, 3)
        return summary

    def _run_single_test(self, test_name: str, test_file_path: str) -> TestResultItem:
        cmd = [
            self.python_exe,
            "-m",
            "pytest",
            f"{test_file_path}::{test_name}",
            "-q",
            "--tb=short"
        ]

        t0 = time.time()
        try:
            res = subprocess.run(
                cmd,
                cwd=str(self.repo_root),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding="utf-8",
                errors="replace",
                timeout=30
            )
            duration = round(time.time() - t0, 3)

            if res.returncode == 0:
                return TestResultItem(
                    test_name=test_name,
                    status="PASSED",
                    duration_seconds=duration
                )
            else:
                output = res.stdout + "\n" + res.stderr
                return TestResultItem(
                    test_name=test_name,
                    status="FAILED",
                    duration_seconds=duration,
                    error_message=output.strip(),
                    is_regression=True  # In regression testing, a failure represents a regression
                )
        except subprocess.TimeoutExpired:
            return TestResultItem(
                test_name=test_name,
                status="ERROR",
                duration_seconds=30.0,
                error_message="Test execution timed out after 30 seconds."
            )
        except Exception as e:
            return TestResultItem(
                test_name=test_name,
                status="ERROR",
                duration_seconds=0.0,
                error_message=str(e)
            )
