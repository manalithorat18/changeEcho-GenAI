"""Markdown report with confidence intervals and paired comparisons."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Dict, List

from src.benchmark import metrics as M


def _col(results: Dict, strat: str, key: str) -> List[float]:
    ids = sorted(results["per_mutant"][strat])
    return [results["per_mutant"][strat][i][key] for i in ids]


def write_markdown(results: Dict, proposed: str, path: Path) -> str:
    strategies = list(results["per_mutant"])
    budgets: List[str] = results["budgets"]
    kmap = results["budget_k"]
    n = len(next(iter(results["per_mutant"].values())))
    L: List[str] = []
    L.append("# ChangeEcho benchmark report\n")
    L.append(f"- Project: `{results['project']}`  |  seed {results['seed']}  |  semantic signal: **{results['semantic_scorer']}**")
    L.append(f"- Test pool: {results['n_pool']} baseline-passing tests (of {results['n_tests']}); full-suite runtime {results.get('suite_seconds', '?')}s")
    mu = results["mutants"]
    L.append(f"- Mutants: **{mu['killed']} killed** (used for ranking), {mu['survived']} survived "
             f"(equivalent or untested - excluded), {mu['timeout']} timed out, {mu['invalid']+mu['crash']} invalid")
    fc = list(results["failing_counts"].values())
    L.append(f"- Failing tests per killed mutant: median {sorted(fc)[len(fc)//2]}, max {max(fc)}")
    L.append("- Ground truth = tests that pass on baseline and fail/error on the mutant (full suite run). "
             "Selection uses only baseline traces + the diff, never mutant results.\n")

    L.append("## Detection rate at a fixed test budget (mean, 95% bootstrap CI)\n")
    L.append("`detect@k` = share of mutants whose regression is caught by at least one of the top-k ranked tests.\n")
    def _label(b):
        return f"detect@{b} ({'mean k shown' if kmap[b] == 'runtime' else 'k=' + str(kmap[b])})"
    head = "| Strategy | " + " | ".join(_label(b) for b in budgets) + " | APFD | median first-fail rank |"
    L.append(head)
    L.append("|" + "---|" * (len(budgets) + 3))
    for s in strategies:
        cells = []
        for b in budgets:
            xs = _col(results, s, f"detect@{b}")
            lo, hi = M.bootstrap_ci(xs)
            cell = f"{M.mean(xs):.2f} [{lo:.2f}, {hi:.2f}]"
            if kmap[b] == "runtime":
                cell += f" (k̄={M.mean(_col(results, s, f'k@{b}')):.0f})"
            cells.append(cell)
        ap = _col(results, s, "apfd")
        lo, hi = M.bootstrap_ci(ap)
        ranks = sorted(_col(results, s, "first_fail_rank"))
        bold = "**" if s == proposed else ""
        L.append(f"| {bold}{s.strip()}{bold} | " + " | ".join(cells) + f" | {M.mean(ap):.3f} [{lo:.3f}, {hi:.3f}] | {ranks[len(ranks)//2]:.1f} |")

    cnt = [b for b in budgets if kmap[b] != "runtime"]
    L.append("\n## Regressions found per test executed (precision@k)\n")
    L.append("| Strategy | " + " | ".join(f"@{b}" for b in cnt) + " |")
    L.append("|" + "---|" * (len(cnt) + 1))
    for s in strategies:
        L.append(f"| {s.strip()} | " + " | ".join(f"{M.mean(_col(results, s, f'precision@{b}')):.3f}" for b in cnt) + " |")

    primary = next((b for b in budgets if kmap[b] != "runtime" and not b.endswith("%")), budgets[0])
    primary = "3" if "3" in budgets else primary
    L.append(f"\n## ChangeEcho vs each baseline (paired over the same {n} mutants)\n")
    L.append(f"Positive difference = ChangeEcho better. W/T/L counted on detect@{primary}.\n")
    L.append(f"| Baseline | ΔAPFD [95% CI] | Δdetect@{primary} [95% CI] | W/T/L |")
    L.append("|---|---|---|---|")
    pa, pd = _col(results, proposed, "apfd"), _col(results, proposed, f"detect@{primary}")
    for s in strategies:
        if s == proposed:
            continue
        da, la, ha = M.paired_diff_ci(pa, _col(results, s, "apfd"))
        dd, ld, hd = M.paired_diff_ci(pd, _col(results, s, f"detect@{primary}"))
        w, t, l = M.win_tie_loss(pd, _col(results, s, f"detect@{primary}"))
        sig = lambda lo, hi: " *" if lo > 0 or hi < 0 else ""
        L.append(f"| {s.strip()} | {da:+.3f} [{la:+.3f}, {ha:+.3f}]{sig(la, ha)} | {dd:+.3f} [{ld:+.3f}, {hd:+.3f}]{sig(ld, hd)} | {w}/{t}/{l} |")
    L.append("\n`*` = 95% CI excludes zero.\n")

    L.append(f"## Detect@{primary} by mutation kind\n")
    by_kind: Dict[str, List[str]] = defaultdict(list)
    for mid, kind in results["kinds"].items():
        by_kind[kind].append(mid)
    kinds = sorted(by_kind)
    L.append("| Strategy | " + " | ".join(f"{k} (n={len(by_kind[k])})" for k in kinds) + " |")
    L.append("|" + "---|" * (len(kinds) + 1))
    for s in strategies:
        row = []
        for k in kinds:
            vals = [results["per_mutant"][s][i][f"detect@{primary}"] for i in by_kind[k]]
            row.append(f"{M.mean(vals):.2f}")
        L.append(f"| {s.strip()} | " + " | ".join(row) + " |")

    L.append("\n## Caveats\n")
    L.append("- Mutants are synthetic single-token changes; they approximate but are not real regressions.")
    L.append("- The semantic signal here is an offline lexical proxy, not an LLM. v2 weights were not tuned on this data (same 0.30/0.35/0.35 as v1). Re-run with `--semantic gemini` for the GenAI claim.")
    L.append("- 'Legacy name heuristic' keyword-matches test names; any strength it shows on a benchmark designed around those names is leakage, not generalisation.")
    L.append("- Results come from one project; conclusions need several projects (see roadmap).")
    text = "\n".join(L) + "\n"
    Path(path).write_text(text, encoding="utf-8")
    return text
