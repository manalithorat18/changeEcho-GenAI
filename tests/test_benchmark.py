"""Tests for the mutation benchmark harness and the two analyzer bug fixes."""
import argparse
import json
import textwrap
from pathlib import Path

import pytest

from src.benchmark import metrics as M
from src.benchmark import mutator
from src.change_analyzer import ChangeAnalyzer
from src.dependency_analyzer import DependencyAnalyzer

SAMPLE = textwrap.dedent('''\
    def is_eligible(student, company):
        """Return True when cgpa >= minimum."""
        return student["cgpa"] >= company["min_cgpa"] and not student["blocked"]
''')


# ---- mutator ---------------------------------------------------------------
def test_mutator_finds_boundary_site_and_ignores_docstring():
    sites = mutator.enumerate_sites(SAMPLE, "pkg/e.py")
    kinds = {s.kind for s in sites}
    assert {"comparison_boundary", "boolean_logic", "negation_removal"} <= kinds
    assert all(s.line == 3 for s in sites)          # docstring line 2 never mutated
    assert all(s.function == "is_eligible" for s in sites)


def test_mutation_diff_touches_exactly_one_line():
    site = next(s for s in mutator.enumerate_sites(SAMPLE, "pkg/e.py") if s.kind == "comparison_boundary")
    mutated = mutator.apply_site(SAMPLE, site)
    assert '> company["min_cgpa"]' in mutated and ">=" not in mutated.splitlines()[2]
    diff = mutator.make_diff("pkg/e.py", SAMPLE, mutated)
    changed = [l for l in diff.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---"))]
    assert len(changed) == 2 and diff.startswith("diff --git a/pkg/e.py b/pkg/e.py")


def test_mutator_skips_test_scopes():
    src = "def test_x():\n    assert 1 >= 0\n"
    assert mutator.enumerate_sites(src, "a.py") == []


def test_sampling_is_seeded_and_balanced():
    sites = mutator.enumerate_sites(SAMPLE * 1, "a.py")
    a = mutator.sample_sites(sites, 3, seed=7)
    b = mutator.sample_sites(sites, 3, seed=7)
    assert [s.describe() for s in a] == [s.describe() for s in b]
    assert len({s.kind for s in a}) == 3


# ---- metrics ---------------------------------------------------------------
def test_metrics_apfd_and_detection():
    ranking = ["a", "b", "c", "d"]
    m = M.metrics_for(ranking, {"b"}, [("1", 1), ("2", 2)])
    assert m["detect@1"] == 0.0 and m["detect@2"] == 1.0
    assert m["first_fail_rank"] == 2.0
    assert m["apfd"] == pytest.approx(1 - 2 / 4 + 1 / 8)
    assert m["precision@2"] == 0.5


def test_resolve_budgets_percent_and_bounds():
    assert M.resolve_budgets(["3", "10%", "500"], 50) == [("3", 3), ("10%", 5), ("500", 50)]
    assert M.resolve_budgets(["1%"], 10) == [("1%", 1)]


def test_paired_comparison_helpers():
    assert M.win_tie_loss([1, 1, 0], [0, 1, 1]) == (1, 1, 1)
    d, lo, hi = M.paired_diff_ci([1, 1, 1, 1], [0, 0, 0, 0])
    assert d == lo == hi == 1.0


# ---- regression tests for the two analyzer bugs fixed alongside --------------
def test_dependency_analyzer_ignores_absolute_parent_dirs(tmp_path):
    root = tmp_path / "tests" / ".hidden" / "proj"      # ancestors named like excluded dirs
    root.mkdir(parents=True)
    (root / "mod.py").write_text("def a():\n    return b()\n\ndef b():\n    return 1\n")
    dep = DependencyAnalyzer(root_dir=str(root))
    dep.build_call_graph()
    assert set(dep.nodes) == {"a", "b"}


def test_dependency_analyzer_still_skips_project_tests_dir(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "helper.py").write_text("def helper():\n    pass\n")
    (tmp_path / "lib.py").write_text("def real():\n    pass\n")
    dep = DependencyAnalyzer(root_dir=str(tmp_path))
    dep.build_call_graph()
    assert set(dep.nodes) == {"real"}


def test_change_analyzer_keeps_leading_b_in_path(tmp_path):
    pkg = tmp_path / "boltons"
    pkg.mkdir()
    (pkg / "x.py").write_text("def f(a):\n    return a > 1\n")
    # No ---/+++ headers: the path must then come from the "diff --git" line, where
    # lstrip("b/") used to strip the leading "b" of "boltons" (latent bug).
    diff = (
        "diff --git a/boltons/x.py b/boltons/x.py\n"
        "@@ -1,2 +1,2 @@\n def f(a):\n-    return a >= 1\n+    return a > 1\n"
    )
    res = ChangeAnalyzer(repo_root=str(tmp_path)).parse_diff(diff)
    assert res.modified_files == ["boltons/x.py"]
    assert [f.function_name for f in res.modified_functions] == ["f"]


# ---- end to end on a tiny project ---------------------------------------------
def test_build_and_evaluate_end_to_end(tmp_path):
    import sys
    from src.benchmark import cli

    proj = tmp_path / "proj"
    (proj / "pkg").mkdir(parents=True)
    (proj / "tests").mkdir()
    (proj / "pkg" / "__init__.py").write_text("")
    (proj / "pkg" / "rules.py").write_text(
        "def is_eligible(cgpa, minimum):\n    return cgpa >= minimum\n\n"
        "def apply(cgpa, minimum):\n    return 'ok' if is_eligible(cgpa, minimum) else 'no'\n\n"
        "def unrelated(x):\n    return x + 1\n"
    )
    (proj / "tests" / "test_rules.py").write_text(
        "from pkg.rules import is_eligible, apply, unrelated\n"
        "def test_equal(): assert is_eligible(7, 7)\n"
        "def test_below(): assert not is_eligible(6, 7)\n"
        "def test_above(): assert is_eligible(8, 7)\n"
        "def test_apply_ok(): assert apply(8, 7) == 'ok'\n"
        "def test_apply_no(): assert apply(1, 7) == 'no'\n"
        "def test_unrelated(): assert unrelated(1) == 2\n"
    )
    out = tmp_path / "out"
    args = argparse.Namespace(
        project=str(proj), src=["pkg"], out=str(out), max_mutants=10, seed=1, workers=1,
        python=sys.executable, baseline_timeout=120, timeout_factor=10,
        budgets="1,2,10%t", repeats=3, semantic="lexical",
    )
    cli.cmd_build(args)
    ds = json.loads((out / "dataset.json").read_text())
    assert sum(m["status"] == "killed" for m in ds["mutants"]) >= 2
    results = cli.cmd_evaluate(args)
    assert (out / "report.md").exists()
    prop = results["per_mutant"]["ChangeEcho v2 (line coverage, 0.30/0.35/0.35)"]
    rnd = results["per_mutant"]["Random"]
    mean = lambda d, k: sum(v[k] for v in d.values()) / len(d)
    assert mean(prop, "apfd") >= mean(rnd, "apfd")


# ---- v2: line coverage, diversity, cost, runtime budgets ---------------------------
from src.benchmark import signals as S                                   # noqa: E402
from src.test_selector import (cost_adjust, default_group_key, diversity_rerank,   # noqa: E402
                               prefix_within_time)


def test_changed_lines_from_diff_handles_add_replace_delete():
    diff = (
        "diff --git a/pkg/m.py b/pkg/m.py\n--- a/pkg/m.py\n+++ b/pkg/m.py\n"
        "@@ -10,4 +10,4 @@\n ctx\n-old\n+new\n ctx2\n"
        "@@ -30,3 +30,2 @@\n keep\n-gone\n tail\n"
    )
    assert S.changed_lines_from_diff(diff) == {"pkg/m.py": {11, 31}}


def test_line_scores_hit_vs_near_miss():
    ctx = S.ChangeContext("", ["f"], ["m.py"], {}, {}, S.Counter(), {"m.py": {99}}, {"m.py": {12}})
    lines = {"hit": {"m.py": [[1, 3], [10, 14]]}, "miss": {"m.py": [[1, 3]]}, "none": {}}
    fn = {"hit": 1.0, "miss": 1.0, "none": 0.0}
    out = S.line_scores(lines, ctx, ["hit", "miss", "none"], fn)            # baseline coverage -> old side
    assert out == {"hit": 1.0, "miss": 0.5, "none": 0.0}
    # modified-tree coverage would be compared against the new-side numbers instead
    assert S.line_scores(lines, ctx, ["hit"], fn, side="new") == {"hit": 0.5}


def test_diversity_rerank_spreads_parametrized_variants():
    scores = {"t.py::a[1]": 1.0, "t.py::a[2]": 0.99, "t.py::a[3]": 0.98, "t.py::b": 0.7, "t.py::c": 0.6}
    order = diversity_rerank(scores)
    assert order[0] == "t.py::a[1]"
    assert order.index("t.py::b") < order.index("t.py::a[2]")      # distinct test beats redundant copy
    assert sorted(order) == sorted(scores)                         # nothing lost
    assert default_group_key("x.py::T::t[3-4]") == "x.py::T::t"


def test_diversity_rerank_zero_penalty_is_plain_sort():
    scores = {"a[1]": 1.0, "a[2]": 0.9, "b": 0.5}
    assert diversity_rerank(scores, penalty=0.0) == ["a[1]", "a[2]", "b"]


def test_cost_adjust_discounts_slow_tests_and_alpha_zero_is_identity():
    adj = cost_adjust({"fast": 1.0, "slow": 1.0}, {"fast": 0.1, "slow": 10.0, "x": 1.0})
    assert adj["fast"] > adj["slow"]
    assert cost_adjust({"a": 0.7}, {"a": 5.0}, alpha=0.0) == {"a": 0.7}


def test_prefix_within_time_always_returns_one_test():
    assert prefix_within_time(["a", "b", "c"], {"a": 1, "b": 5, "c": 1}, 3) == ["a"]
    assert prefix_within_time(["a", "b"], {"a": 9, "b": 1}, 1) == ["a"]
    assert prefix_within_time(["a", "b", "c"], {"a": 1, "b": 1, "c": 1}, 2) == ["a", "b"]


def test_probe_plugin_records_line_ranges(tmp_path):
    import sys
    from src.benchmark.runner import run_suite

    (tmp_path / "lib.py").write_text("def f(x):\n    if x > 1:\n        return 1\n    return 0\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_lib.py").write_text("from lib import f\ndef test_hi(): assert f(5) == 1\ndef test_lo(): assert f(0) == 0\n")
    run = run_suite(tmp_path, 60, python=sys.executable, trace="lines")
    assert run.status == "ok"
    hi = run.lines["tests/test_lib.py::test_hi"]["lib.py"]
    lo = run.lines["tests/test_lib.py::test_lo"]["lib.py"]
    covered = lambda rng, ln: any(a <= ln <= b for a, b in rng)
    assert covered(hi, 3) and not covered(lo, 3)           # `return 1` only on the high path
    assert covered(lo, 4) and not covered(hi, 4)
    assert run_suite(tmp_path, 60, python=sys.executable, trace="none").traces == {}


def test_test_runner_does_not_pick_foreign_platform_venv(tmp_path):
    import os, sys
    from src.test_runner import TestRunner

    bad = tmp_path / ".venv" / "Scripts"                    # Windows layout holding a non-executable file
    bad.mkdir(parents=True)
    (bad / "python.exe").write_bytes(b"MZ not executable")
    if os.name != "nt":
        assert TestRunner(repo_root=str(tmp_path)).python_exe == sys.executable


def test_demo_script_produces_report_on_bundled_project(tmp_path):
    import subprocess, sys
    script = Path(__file__).resolve().parents[1] / "scripts" / "run_demo_benchmark.py"
    proc = subprocess.run([sys.executable, str(script), "--out", str(tmp_path / "o"), "--max-mutants", "14"],
                          capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stdout[-800:] + proc.stderr[-800:]
    report = (tmp_path / "o" / "report.md").read_text(encoding="utf-8")
    assert "ChangeEcho v2" in report and "killed" in report
    assert "Report written to:" in proc.stdout
