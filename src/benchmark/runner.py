"""Run a project's pytest suite under the probe plugin and collect structured results."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

PLUGIN_DIR = str(Path(__file__).resolve().parent)
IGNORE = shutil.ignore_patterns(
    ".git", ".venv", "venv", "__pycache__", "*.pyc", ".pytest_cache", ".mypy_cache",
    ".tox", "node_modules", "*.egg-info", "build", "dist", ".sf",
)


@dataclass
class SuiteRun:
    status: str                       # ok | timeout | crash
    wall_seconds: float
    tests: Dict[str, Dict] = field(default_factory=dict)    # nodeid -> {outcome,duration}
    traces: Dict[str, List[str]] = field(default_factory=dict)
    lines: Dict[str, Dict[str, List[List[int]]]] = field(default_factory=dict)   # nodeid -> file -> [[a,b],..]
    exit_code: Optional[int] = None
    tail: str = ""


def copy_project(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=IGNORE)


def run_suite(
    project_dir: Path,
    timeout: float,
    python: str = sys.executable,
    pytest_args: Optional[List[str]] = None,
    trace: str = "none",
) -> SuiteRun:
    """``trace``: "none" | "calls" | "lines" (see probe_plugin). Tracing slows tests, so
    durations/outcomes used for ground truth and cost come from ``trace="none"`` runs."""
    project_dir = Path(project_dir).resolve()
    fd, out_path = tempfile.mkstemp(suffix=".json", prefix="ce_probe_")
    os.close(fd)
    os.unlink(out_path)
    env = dict(os.environ)
    env.update(
        CE_PROBE_ROOT=str(project_dir),
        CE_PROBE_OUT=out_path,
        CE_PROBE_TRACE=trace,
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=os.pathsep.join(
            [str(project_dir)]
            + ([str(project_dir / "src")] if (project_dir / "src").is_dir() else [])   # src/ layout
            + [PLUGIN_DIR]
        ),
        PYTEST_DISABLE_PLUGIN_AUTOLOAD=env.get("PYTEST_DISABLE_PLUGIN_AUTOLOAD", ""),
    )
    cmd = [python, "-m", "pytest", "-p", "probe_plugin", "-q", "--no-header", "-p", "no:cacheprovider",
           "-p", "no:randomly", "-p", "no:xdist", *(pytest_args or [])]
    t0 = time.time()
    try:
        proc = subprocess.run(
            cmd, cwd=str(project_dir), env=env, capture_output=True, text=True,
            errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return SuiteRun("timeout", time.time() - t0)
    wall = time.time() - t0
    tail = "\n".join((proc.stdout or "").splitlines()[-8:])
    if not os.path.exists(out_path):
        return SuiteRun("crash", wall, exit_code=proc.returncode, tail=tail + "\n" + (proc.stderr or "")[-500:])
    try:
        with open(out_path, encoding="utf-8") as f:
            data = json.load(f)
    finally:
        os.unlink(out_path)
    return SuiteRun("ok", wall, data["tests"], data["traces"], data.get("lines", {}), data.get("exit"), tail)
