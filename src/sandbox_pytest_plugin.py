"""Pytest plugin loaded only inside ChangeEcho's restricted test container.

Per test it records (a) the names of functions called from /workspace (``traces``, unchanged
format) and (b) the executed line ranges of non-test source files (``lines``), which lets
ChangeEcho tell whether a test ran the exact lines a diff touches.
"""

import json
import os
import sys
import pytest

WORKSPACE = os.environ.get("CHANGEECHO_WORKSPACE", "/workspace").replace("\\", "/").rstrip("/") + "/"
_SKIP_DIRS = {"tests", "test", "testing", ".venv", "venv", "site-packages", "__pycache__", "build"}
_relative_cache = {}


def _relative_source(filename):
    """Workspace-relative path of a project *source* file, or '' for tests/third-party/stdlib."""
    hit = _relative_cache.get(filename)
    if hit is not None:
        return hit
    path = filename.replace("\\", "/")
    rel = ""
    if path.startswith(WORKSPACE):
        candidate = path[len(WORKSPACE):]
        parts = candidate.split("/")
        base = parts[-1]
        if not (set(parts[:-1]) & _SKIP_DIRS) and not base.startswith("test_") \
                and not base.endswith("_test.py") and base != "conftest.py":
            rel = candidate
    _relative_cache[filename] = rel
    return rel


def _ranges(numbers):
    """Compress line numbers into inclusive [first, last] ranges."""
    out, start, prev = [], None, None
    for number in sorted(numbers):
        if start is None:
            start = prev = number
        elif number == prev + 1:
            prev = number
        else:
            out.append([start, prev])
            start = prev = number
    if start is not None:
        out.append([start, prev])
    return out


class ChangeEchoTracePlugin:
    def __init__(self):
        self.test_calls = {}
        self.test_lines = {}
        self.test_results = {}

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        calls = set()
        lines = {}
        self.test_calls[item.nodeid] = calls
        self.test_lines[item.nodeid] = lines

        def make_local(seen):
            def local(frame, event, arg):
                if event == "line":
                    seen.add(frame.f_lineno)
                return local
            return local

        def trace(frame, event, arg):
            if event != "call":
                return None
            filename = frame.f_code.co_filename.replace("\\", "/")
            if not filename.startswith(WORKSPACE):
                return None
            calls.add(frame.f_code.co_name)
            relative = _relative_source(frame.f_code.co_filename)
            if not relative:
                return None
            seen = lines.setdefault(relative, set())
            seen.add(frame.f_lineno)
            return make_local(seen)

        sys.settrace(trace)
        try:
            yield
        finally:
            sys.settrace(None)

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.test_results[report.nodeid] = "FAILED"
        elif report.when == "call" and report.passed:
            self.test_results[report.nodeid] = "PASSED"
        elif report.skipped:
            self.test_results[report.nodeid] = "SKIPPED"

    def pytest_sessionfinish(self, session, exitstatus):
        result = {
            "results": self.test_results,
            "traces": {name: sorted(calls) for name, calls in self.test_calls.items()},
            "lines": {
                name: {path: _ranges(numbers) for path, numbers in per_file.items()}
                for name, per_file in self.test_lines.items()
            },
        }
        print("CHANGEECHO_RESULT=" + json.dumps(result, sort_keys=True, separators=(",", ":")))


def pytest_configure(config):
    config.pluginmanager.register(ChangeEchoTracePlugin(), "changeecho-trace")