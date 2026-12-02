"""pytest plugin: record per-test outcome, duration and executed project functions.

Activated with ``-p probe_plugin``; configured through environment variables:
  CE_PROBE_ROOT  project root (only code under it is traced)
  CE_PROBE_OUT   path of the JSON file to write
  CE_PROBE_TRACE "none" (outcomes/durations only, fastest), "calls" (+ executed functions)
                 or "lines" (+ executed line numbers per file; default)
Traced functions are recorded as ``<relative/path.py>::<qualname>``; executed lines as
``{relative/path.py: [[first, last], ...]}`` (inclusive ranges).
"""
import json
import os
import sys

import pytest

_ROOT = os.path.realpath(os.environ.get("CE_PROBE_ROOT", os.getcwd()))
_OUT = os.environ.get("CE_PROBE_OUT", "")
_SKIP_DIRS = {"tests", "test", "testing", ".venv", "venv", "site-packages", "__pycache__", ".git", "build"}

_MODE = os.environ.get("CE_PROBE_TRACE", "lines")

_tests = {}
_traces = {}
_lines = {}
_current = {"id": None, "calls": None, "lines": None}
_file_cache = {}


def _relevant(filename):
    hit = _file_cache.get(filename)
    if hit is not None:
        return hit
    rel = None
    if filename.startswith("<"):  # <frozen os>, <string>, ...
        _file_cache[filename] = ""
        return ""
    real = os.path.realpath(filename)
    if real.startswith(_ROOT + os.sep):
        rel = os.path.relpath(real, _ROOT).replace(os.sep, "/")
        parts = rel.split("/")
        base = parts[-1]
        if (set(parts[:-1]) & _SKIP_DIRS) or base.startswith("test_") or base.endswith("_test.py") or base == "conftest.py":
            rel = None
    _file_cache[filename] = rel or ""
    return rel or ""


def _global_trace(frame, event, arg):
    """sys.settrace hook: record the function and (in lines mode) each executed line."""
    if event != "call":
        return None
    code = frame.f_code
    rel = _relevant(code.co_filename)
    if not rel:
        return None                      # no line tracing for stdlib / third-party / test code
    _current["calls"].add(f"{rel}::{getattr(code, 'co_qualname', code.co_name)}")
    if _MODE != "lines":
        return None
    seen = _current["lines"].setdefault(rel, set())
    seen.add(frame.f_lineno)

    def _local(frame, event, arg):
        if event == "line":
            seen.add(frame.f_lineno)
        return _local

    return _local


def _ranges(nums):
    out, start, prev = [], None, None
    for n in sorted(nums):
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append([start, prev])
            start = prev = n
    if start is not None:
        out.append([start, prev])
    return out


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item, nextitem):
    if _MODE == "none":
        return (yield)
    _current["id"] = item.nodeid
    _current["calls"] = set()
    _current["lines"] = {}
    sys.settrace(_global_trace)
    try:
        return (yield)
    finally:
        sys.settrace(None)
        _traces[item.nodeid] = sorted(_current["calls"])
        if _MODE == "lines":
            _lines[item.nodeid] = {f: _ranges(v) for f, v in _current["lines"].items()}
        _current["id"] = None


def pytest_runtest_logreport(report):
    rec = _tests.setdefault(report.nodeid, {"outcome": "passed", "duration": 0.0})
    rec["duration"] += float(getattr(report, "duration", 0.0) or 0.0)
    if report.when == "setup" and report.failed:
        rec["outcome"] = "error"
    elif report.when == "setup" and report.skipped:
        rec["outcome"] = "skipped"
    elif report.when == "call":
        if report.failed:
            rec["outcome"] = "failed"
        elif report.skipped:
            rec["outcome"] = "skipped"
        # xfail reports arrive as skipped/passed with wasxfail; treat as skipped
        if hasattr(report, "wasxfail"):
            rec["outcome"] = "skipped"
    elif report.when == "teardown" and report.failed and rec["outcome"] == "passed":
        rec["outcome"] = "error"


def pytest_sessionfinish(session, exitstatus):
    if _OUT:
        with open(_OUT, "w", encoding="utf-8") as f:
            json.dump({"tests": _tests, "traces": _traces, "lines": _lines, "exit": int(exitstatus)}, f)
