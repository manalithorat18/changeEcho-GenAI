# ChangeEcho benchmark report

- Project: `examples/shop_demo`  |  seed 1  |  semantic signal: **lexical-proxy**
- Test pool: 53 baseline-passing tests (of 53); full-suite runtime 0.01s
- Mutants: **69 killed** (used for ranking), 11 survived (equivalent or untested - excluded), 0 timed out, 0 invalid
- Failing tests per killed mutant: median 2, max 17
- Ground truth = tests that pass on baseline and fail/error on the mutant (full suite run). Selection uses only baseline traces + the diff, never mutant results.

## Detection rate at a fixed test budget (mean, 95% bootstrap CI)

`detect@k` = share of mutants whose regression is caught by at least one of the top-k ranked tests.

| Strategy | detect@1 (k=1) | detect@3 (k=3) | detect@5 (k=5) | detect@10% (k=6) | detect@5%t (mean k shown) | detect@10%t (mean k shown) | APFD | median first-fail rank |
|---|---|---|---|---|---|---|---|---|
| Random | 0.05 [0.03, 0.08] | 0.14 [0.10, 0.18] | 0.23 [0.18, 0.28] | 0.26 [0.21, 0.31] | 0.10 [0.07, 0.13] (k̄=2) | 0.22 [0.17, 0.27] (k̄=5) | 0.663 [0.622, 0.703] | 18.2 |
| Dependency-only (static) | 0.28 [0.23, 0.34] | 0.68 [0.61, 0.74] | 0.89 [0.83, 0.93] | 0.92 [0.87, 0.96] | 0.52 [0.45, 0.58] (k̄=2) | 0.87 [0.81, 0.92] (k̄=5) | 0.945 [0.925, 0.958] | 2.8 |
| Function-trace-only | 0.20 [0.16, 0.25] | 0.55 [0.49, 0.62] | 0.73 [0.67, 0.80] | 0.78 [0.72, 0.84] | 0.39 [0.33, 0.45] (k̄=2) | 0.72 [0.65, 0.78] (k̄=5) | 0.921 [0.901, 0.936] | 3.7 |
| Line-coverage-only | 0.33 [0.26, 0.40] | 0.67 [0.60, 0.74] | 0.81 [0.74, 0.87] | 0.84 [0.78, 0.90] | 0.53 [0.45, 0.60] (k̄=2) | 0.80 [0.73, 0.86] (k̄=5) | 0.938 [0.917, 0.952] | 2.8 |
| Semantic-only (lexical proxy) | 0.51 [0.39, 0.62] | 0.72 [0.61, 0.82] | 0.86 [0.77, 0.93] | 0.90 [0.83, 0.96] | 0.59 [0.48, 0.71] (k̄=2) | 0.80 [0.70, 0.88] (k̄=5) | 0.958 [0.947, 0.968] | 1.4 |
| LLM-only (legacy name heuristic) | 0.11 [0.06, 0.16] | 0.23 [0.15, 0.32] | 0.30 [0.20, 0.41] | 0.42 [0.32, 0.52] | 0.18 [0.12, 0.26] (k̄=2) | 0.30 [0.20, 0.41] (k̄=5) | 0.825 [0.782, 0.863] | 7.6 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | 0.51 [0.39, 0.62] | 0.83 [0.72, 0.91] | 0.91 [0.84, 0.97] | 0.97 [0.93, 1.00] | 0.70 [0.59, 0.81] (k̄=2) | 0.91 [0.84, 0.97] (k̄=5) | 0.968 [0.959, 0.975] | 1.3 |
| **ChangeEcho v2 (line coverage, 0.30/0.35/0.35)** | 0.61 [0.50, 0.72] | 0.86 [0.77, 0.93] | 0.97 [0.93, 1.00] | 0.99 [0.96, 1.00] | 0.77 [0.67, 0.87] (k̄=2) | 0.97 [0.93, 1.00] (k̄=5) | 0.973 [0.966, 0.980] | 1.0 |
| ChangeEcho v2 + cost-aware | 0.58 [0.46, 0.70] | 0.88 [0.81, 0.96] | 0.97 [0.93, 1.00] | 0.97 [0.93, 1.00] | 0.78 [0.68, 0.88] (k̄=2) | 0.97 [0.93, 1.00] (k̄=5) | 0.974 [0.967, 0.980] | 1.0 |
| ChangeEcho v2 + diversity | 0.61 [0.50, 0.72] | 0.86 [0.77, 0.93] | 0.97 [0.93, 1.00] | 0.99 [0.96, 1.00] | 0.77 [0.67, 0.87] (k̄=2) | 0.97 [0.93, 1.00] (k̄=5) | 0.973 [0.966, 0.980] | 1.0 |
| ChangeEcho v2 + diversity + cost-aware | 0.58 [0.46, 0.70] | 0.88 [0.81, 0.96] | 0.97 [0.93, 1.00] | 0.97 [0.93, 1.00] | 0.78 [0.68, 0.88] (k̄=2) | 0.97 [0.93, 1.00] (k̄=5) | 0.974 [0.967, 0.980] | 1.0 |
| v2 minus dependency | 0.64 [0.53, 0.75] | 0.81 [0.71, 0.90] | 0.93 [0.87, 0.99] | 0.94 [0.88, 0.99] | 0.75 [0.65, 0.86] (k̄=2) | 0.93 [0.87, 0.99] (k̄=5) | 0.971 [0.963, 0.978] | 1.0 |
| v2 minus line coverage | 0.51 [0.39, 0.62] | 0.83 [0.72, 0.91] | 0.90 [0.83, 0.96] | 0.97 [0.93, 1.00] | 0.70 [0.59, 0.81] (k̄=2) | 0.90 [0.83, 0.96] (k̄=5) | 0.967 [0.959, 0.975] | 1.3 |
| v2 minus semantic | 0.47 [0.40, 0.55] | 0.80 [0.74, 0.85] | 0.94 [0.89, 0.98] | 0.96 [0.92, 0.99] | 0.69 [0.61, 0.76] (k̄=2) | 0.93 [0.89, 0.97] (k̄=5) | 0.960 [0.942, 0.971] | 2.2 |

## Regressions found per test executed (precision@k)

| Strategy | @1 | @3 | @5 | @10% |
|---|---|---|---|---|
| Random | 0.052 | 0.055 | 0.058 | 0.057 |
| Dependency-only (static) | 0.283 | 0.283 | 0.267 | 0.249 |
| Function-trace-only | 0.201 | 0.240 | 0.237 | 0.230 |
| Line-coverage-only | 0.329 | 0.331 | 0.297 | 0.283 |
| Semantic-only (lexical proxy) | 0.507 | 0.307 | 0.261 | 0.232 |
| LLM-only (legacy name heuristic) | 0.109 | 0.104 | 0.090 | 0.101 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | 0.510 | 0.354 | 0.281 | 0.267 |
| ChangeEcho v2 (line coverage, 0.30/0.35/0.35) | 0.610 | 0.401 | 0.324 | 0.291 |
| ChangeEcho v2 + cost-aware | 0.580 | 0.415 | 0.333 | 0.297 |
| ChangeEcho v2 + diversity | 0.610 | 0.401 | 0.324 | 0.291 |
| ChangeEcho v2 + diversity + cost-aware | 0.580 | 0.415 | 0.333 | 0.297 |
| v2 minus dependency | 0.639 | 0.401 | 0.327 | 0.307 |
| v2 minus line coverage | 0.510 | 0.355 | 0.277 | 0.261 |
| v2 minus semantic | 0.471 | 0.409 | 0.348 | 0.330 |

## ChangeEcho vs each baseline (paired over the same 69 mutants)

Positive difference = ChangeEcho better. W/T/L counted on detect@3.

| Baseline | ΔAPFD [95% CI] | Δdetect@3 [95% CI] | W/T/L |
|---|---|---|---|
| Random | +0.310 [+0.269, +0.351] * | +0.714 [+0.622, +0.796] * | 59/4/6 |
| Dependency-only (static) | +0.029 [+0.014, +0.049] * | +0.172 [+0.078, +0.261] * | 44/16/9 |
| Function-trace-only | +0.052 [+0.036, +0.074] * | +0.303 [+0.204, +0.394] * | 52/7/10 |
| Line-coverage-only | +0.035 [+0.019, +0.057] * | +0.181 [+0.083, +0.278] * | 36/23/10 |
| Semantic-only (lexical proxy) | +0.015 [+0.009, +0.021] * | +0.138 [+0.058, +0.225] * | 10/59/0 |
| LLM-only (legacy name heuristic) | +0.148 [+0.113, +0.189] * | +0.623 [+0.520, +0.722] * | 52/17/0 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | +0.006 [+0.003, +0.009] * | +0.029 [+0.000, +0.072] | 2/67/0 |
| ChangeEcho v2 + cost-aware | -0.001 [-0.004, +0.003] | -0.029 [-0.087, +0.014] | 1/65/3 |
| ChangeEcho v2 + diversity | +0.000 [+0.000, +0.000] | +0.000 [+0.000, +0.000] | 0/69/0 |
| ChangeEcho v2 + diversity + cost-aware | -0.001 [-0.004, +0.003] | -0.029 [-0.087, +0.014] | 1/65/3 |
| v2 minus dependency | +0.002 [-0.000, +0.005] | +0.043 [+0.000, +0.101] | 3/66/0 |
| v2 minus line coverage | +0.006 [+0.004, +0.009] * | +0.029 [+0.000, +0.072] | 2/67/0 |
| v2 minus semantic | +0.013 [+0.001, +0.032] * | +0.055 [-0.032, +0.139] | 28/32/9 |

`*` = 95% CI excludes zero.

## Detect@3 by mutation kind

| Strategy | arithmetic (n=15) | boolean_logic (n=3) | comparison_boundary (n=16) | constant (n=33) | negation_removal (n=2) |
|---|---|---|---|---|---|
| Random | 0.19 | 0.33 | 0.06 | 0.13 | 0.25 |
| Dependency-only (static) | 0.71 | 0.93 | 0.59 | 0.68 | 0.90 |
| Function-trace-only | 0.68 | 0.70 | 0.43 | 0.52 | 0.85 |
| Line-coverage-only | 0.81 | 0.70 | 0.46 | 0.70 | 0.85 |
| Semantic-only (lexical proxy) | 0.53 | 0.67 | 0.75 | 0.77 | 1.00 |
| LLM-only (legacy name heuristic) | 0.20 | 0.33 | 0.25 | 0.24 | 0.00 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | 0.67 | 1.00 | 0.94 | 0.82 | 1.00 |
| ChangeEcho v2 (line coverage, 0.30/0.35/0.35) | 0.73 | 1.00 | 0.94 | 0.85 | 1.00 |
| ChangeEcho v2 + cost-aware | 0.73 | 1.00 | 1.00 | 0.88 | 1.00 |
| ChangeEcho v2 + diversity | 0.73 | 1.00 | 0.94 | 0.85 | 1.00 |
| ChangeEcho v2 + diversity + cost-aware | 0.73 | 1.00 | 1.00 | 0.88 | 1.00 |
| v2 minus dependency | 0.73 | 1.00 | 0.81 | 0.82 | 1.00 |
| v2 minus line coverage | 0.67 | 1.00 | 0.94 | 0.82 | 1.00 |
| v2 minus semantic | 0.88 | 0.97 | 0.72 | 0.79 | 0.75 |

## Caveats

- Mutants are synthetic single-token changes; they approximate but are not real regressions.
- The semantic signal here is an offline lexical proxy, not an LLM. v2 weights were not tuned on this data (same 0.30/0.35/0.35 as v1). Re-run with `--semantic gemini` for the GenAI claim.
- 'Legacy name heuristic' keyword-matches test names; any strength it shows on a benchmark designed around those names is leakage, not generalisation.
- Results come from one project; conclusions need several projects (see roadmap).
