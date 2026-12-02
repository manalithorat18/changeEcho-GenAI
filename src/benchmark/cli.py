"""Command line entry point:  python -m src.benchmark.cli {build,evaluate,run} ..."""
from __future__ import annotations

import argparse
import json
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.benchmark import mutator, runner  # noqa: E402


def _print_console_report(text: str) -> None:
    encoding = getattr(sys.stdout, "encoding", None)
    if encoding:
        text = text.encode(encoding, errors="backslashreplace").decode(encoding)
    print(text)


# ----------------------------------------------------------------------------- build
def _run_mutant(idx: int, site, baseline_dir: Path, work_root: Path, timeout: float, python: str, baseline_tests: Dict):
    src_file = baseline_dir / site.file
    original = src_file.read_text(encoding="utf-8")
    mutated = mutator.apply_site(original, site)
    diff = mutator.make_diff(site.file, original, mutated)
    work = work_root / f"m{idx:04d}"
    try:
        runner.copy_project(baseline_dir, work)
        (work / site.file).write_text(mutated, encoding="utf-8")
        run = runner.run_suite(work, timeout=timeout, python=python, trace="none")
    finally:
        runner.shutil.rmtree(work, ignore_errors=True)
    rec = {"id": f"m{idx:04d}", "site": site.to_dict(), "diff": diff, "wall_seconds": round(run.wall_seconds, 2)}
    if run.status != "ok":
        rec.update(status=run.status, failing=[])
    elif not run.tests:
        rec.update(status="invalid", failing=[])      # e.g. syntax/collection error wiped the run
    else:
        failing = sorted(
            t for t, b in baseline_tests.items()
            if b["outcome"] == "passed" and run.tests.get(t, {}).get("outcome") in ("failed", "error")
        )
        rec.update(status="killed" if failing else "survived", failing=failing)
    return rec


def _baseline_runs(baseline_dir: Path, a):
    """Untraced run (outcomes + honest durations) and traced run (function + line coverage)."""
    base = runner.run_suite(baseline_dir, timeout=a.baseline_timeout, python=a.python, trace="none")
    if base.status != "ok":
        raise SystemExit(f"[build] baseline run failed: {base.status}\n{base.tail}")
    traced = runner.run_suite(baseline_dir, timeout=a.baseline_timeout * 3, python=a.python, trace="lines")
    if traced.status != "ok":
        raise SystemExit(f"[build] traced baseline run failed: {traced.status}\n{traced.tail}")
    return base, dict(base.tests), traced


def cmd_rebaseline(a) -> None:
    """Refresh baseline outcomes/durations/traces/line coverage of an existing dataset (mutant ground truth is kept)."""
    out = Path(a.out).resolve()
    path = out / "dataset.json"
    ds = json.loads(path.read_text(encoding="utf-8"))
    base, outcomes, traced = _baseline_runs(out / "baseline", a)
    before = {t for t, v in ds["baseline_tests"].items() if v["outcome"] == "passed"}
    after = {t for t, v in outcomes.items() if v["outcome"] == "passed"}
    if before != after:
        print(f"[rebaseline] WARNING: passing set changed ({len(before ^ after)} tests differ) - flaky tests? "
              f"Ground truth for affected mutants may be unreliable.")
    ds.update(baseline_tests=outcomes, baseline_traces=traced.traces, baseline_lines=traced.lines,
              baseline_wall_seconds=base.wall_seconds)
    path.write_text(json.dumps(ds, indent=1), encoding="utf-8")
    print(f"[rebaseline] updated {path}: {len(after)} passing tests, line coverage for {len(traced.lines)} tests")


def cmd_build(a) -> Path:
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    project = Path(a.project).resolve()
    baseline_dir = out / "baseline"
    runner.copy_project(project, baseline_dir)
    print(f"[build] baseline copied to {baseline_dir}")

    base, outcomes, traced = _baseline_runs(baseline_dir, a)
    passed = [t for t, v in outcomes.items() if v["outcome"] == "passed"]
    print(f"[build] baseline: {len(outcomes)} tests, {len(passed)} passed, {base.wall_seconds:.1f}s untraced "
          f"({traced.wall_seconds:.1f}s with line tracing)")
    if len(passed) < 5:
        raise SystemExit("[build] fewer than 5 passing baseline tests - not enough to rank.")

    sites = mutator.collect_sites(baseline_dir, a.src)
    print(f"[build] {len(sites)} mutation sites; sampling {a.max_mutants} (seed={a.seed})")
    picks = mutator.sample_sites(sites, a.max_mutants, a.seed)
    timeout = max(30.0, a.timeout_factor * base.wall_seconds)
    work_root = out / "_work"
    work_root.mkdir(exist_ok=True)

    records: List[Dict] = []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_run_mutant, i, s, baseline_dir, work_root, timeout, a.python, outcomes) for i, s in enumerate(picks)]
        for n, f in enumerate(as_completed(futs), 1):
            records.append(f.result())
            if n % 5 == 0 or n == len(futs):
                k = sum(1 for r in records if r["status"] == "killed")
                print(f"[build] {n}/{len(futs)} mutants run, {k} killed ({time.time() - t0:.0f}s)")
    runner.shutil.rmtree(work_root, ignore_errors=True)
    records.sort(key=lambda r: r["id"])

    dataset = {
        "project": str(project), "src": a.src, "seed": a.seed,
        "baseline_wall_seconds": base.wall_seconds,
        "baseline_tests": outcomes, "baseline_traces": traced.traces, "baseline_lines": traced.lines,
        "mutants": records,
    }
    (out / "dataset.json").write_text(json.dumps(dataset, indent=1), encoding="utf-8")
    print(f"[build] wrote {out / 'dataset.json'}")
    return out


# ----------------------------------------------------------------------------- evaluate
def cmd_evaluate(a) -> Dict:
    from src.benchmark import metrics as M
    from src.benchmark import signals as S
    from src.benchmark.strategies import DIVERSIFIED, PROPOSED, STRATEGIES, Signals, rank
    from src.test_selector import prefix_within_time
    from src.dependency_analyzer import DependencyAnalyzer

    out = Path(a.out).resolve()
    ds = json.loads((out / "dataset.json").read_text(encoding="utf-8"))
    baseline_dir = out / "baseline"
    pool = [t for t, v in ds["baseline_tests"].items() if v["outcome"] == "passed"]
    index = S.build_test_index(baseline_dir, pool)
    dep = DependencyAnalyzer(root_dir=str(baseline_dir))
    dep.build_call_graph()
    if not dep.nodes:
        raise SystemExit("[evaluate] dependency analyzer found no functions in the baseline project.")

    sem_scorer = {"lexical": S.LexicalSemanticScorer, "gemini": S.GeminiSemanticScorer}[a.semantic]()
    legacy_scorer = S.LegacyNameHeuristicScorer()
    killed = [m for m in ds["mutants"] if m["status"] == "killed"]
    if not killed:
        raise SystemExit("[evaluate] no killed mutants - the test suite detected none of the mutations.")

    if not ds.get("baseline_lines"):
        raise SystemExit("[evaluate] dataset has no line coverage - run: python -m src.benchmark.cli rebaseline --out OUT")
    durations = {t: float(ds["baseline_tests"][t].get("duration", 0.0)) for t in pool}
    total_time = sum(durations.values())
    specs = [s.strip() for s in a.budgets.split(",")]
    count_specs = [x for x in specs if not x.endswith("%t")]
    time_specs = [x for x in specs if x.endswith("%t")]
    budgets = M.resolve_budgets(count_specs, len(pool))
    per_mut: Dict[str, Dict[str, Dict[str, float]]] = {name: {} for name in STRATEGIES}

    for m in killed:
        ctx = S.analyze_change(baseline_dir, m["diff"], dep)
        fn_trace = S.trace_scores(ds["baseline_traces"], ctx, pool)
        sig = Signals(
            tests=pool,
            dep=S.dependency_scores(index, ctx),
            trace=fn_trace,
            line=S.line_scores(ds["baseline_lines"], ctx, pool, fn_trace),
            sem=sem_scorer.score(index, ctx),
            legacy=legacy_scorer.score(index, ctx),
            durations=durations,
        )
        failing = set(m["failing"]) & set(pool)
        for name, fn in STRATEGIES.items():
            scores = fn(sig)
            runs = []
            for r in range(a.repeats):
                ranking = rank(scores, seed=zlib.crc32(f"{m['id']}:{r}".encode()), diversify=name in DIVERSIFIED)
                bl = list(budgets)
                extra: Dict[str, float] = {}
                for ts in time_specs:                       # runtime budget: ranked prefix within X% of suite time
                    k = len(prefix_within_time(ranking, durations, total_time * int(ts[:-2]) / 100.0))
                    bl.append((ts, k))
                    extra[f"k@{ts}"] = float(k)
                met = M.metrics_for(ranking, failing, bl)
                met.update(extra)
                runs.append(met)
            per_mut[name][m["id"]] = {k: M.mean([r[k] for r in runs]) for k in runs[0]}

    results = {
        "project": ds["project"], "seed": ds["seed"], "semantic_scorer": sem_scorer.name,
        "n_tests": len(ds["baseline_tests"]), "n_pool": len(pool),
        "mutants": {s: sum(1 for m in ds["mutants"] if m["status"] == s) for s in ("killed", "survived", "timeout", "invalid", "crash")},
        "budgets": [b[0] for b in budgets] + time_specs,
        "budget_k": {**dict(budgets), **{t: "runtime" for t in time_specs}},
        "suite_seconds": round(total_time, 2),
        "per_mutant": per_mut,
        "kinds": {m["id"]: m["site"]["kind"] for m in killed},
        "failing_counts": {m["id"]: len(m["failing"]) for m in killed},
    }
    (out / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    from src.benchmark.report import write_markdown
    md = write_markdown(results, PROPOSED, out / "report.md")
    _print_console_report(md)
    return results


def main(argv: Optional[List[str]] = None) -> None:
    p = argparse.ArgumentParser(prog="changeecho-benchmark")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common_build(sp):
        sp.add_argument("--project", required=True, help="project root containing the pytest suite")
        sp.add_argument("--src", action="append", required=True, help="source dir/file (relative to project) to mutate; repeatable")
        sp.add_argument("--out", required=True)
        sp.add_argument("--max-mutants", type=int, default=60)
        sp.add_argument("--seed", type=int, default=1)
        sp.add_argument("--workers", type=int, default=4)
        sp.add_argument("--python", default=sys.executable, help="interpreter that has the project's test deps")
        sp.add_argument("--baseline-timeout", type=float, default=900)
        sp.add_argument("--timeout-factor", type=float, default=5.0)

    def common_eval(sp):
        sp.add_argument("--budgets", default="1,3,5,10%,5%t,10%t", help="counts, percents of suite size (10%%), or runtime percents (5%%t)")
        sp.add_argument("--repeats", type=int, default=10, help="tie-break draws averaged per mutant")
        sp.add_argument("--semantic", choices=["lexical", "gemini"], default="lexical")

    rb = sub.add_parser("rebaseline", help="refresh baseline traces/line coverage of an existing dataset")
    rb.add_argument("--out", required=True)
    rb.add_argument("--python", default=sys.executable)
    rb.add_argument("--baseline-timeout", type=float, default=900)
    b = sub.add_parser("build"); common_build(b)
    e = sub.add_parser("evaluate"); e.add_argument("--out", required=True); common_eval(e)
    r = sub.add_parser("run"); common_build(r); common_eval(r)
    a = p.parse_args(argv)
    if a.cmd == "rebaseline":
        cmd_rebaseline(a)
    elif a.cmd == "build":
        cmd_build(a)
    elif a.cmd == "evaluate":
        cmd_evaluate(a)
    else:
        cmd_build(a)
        cmd_evaluate(a)


if __name__ == "__main__":
    main()
