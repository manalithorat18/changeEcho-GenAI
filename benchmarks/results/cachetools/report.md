# ChangeEcho benchmark report

- Project: `/tmp/proj/cachetools-7.2.4`  |  seed 1  |  semantic signal: **lexical-proxy**
- Test pool: 366 baseline-passing tests (of 366); full-suite runtime 0.21s
- Mutants: **98 killed** (used for ranking), 20 survived (equivalent or untested - excluded), 2 timed out, 0 invalid
- Failing tests per killed mutant: median 5, max 234
- Ground truth = tests that pass on baseline and fail/error on the mutant (full suite run). Selection uses only baseline traces + the diff, never mutant results.

## Detection rate at a fixed test budget (mean, 95% bootstrap CI)

`detect@k` = share of mutants whose regression is caught by at least one of the top-k ranked tests.

| Strategy | detect@1 (k=1) | detect@3 (k=3) | detect@5 (k=5) | detect@10% (k=37) | detect@5%t (mean k shown) | detect@10%t (mean k shown) | APFD | median first-fail rank |
|---|---|---|---|---|---|---|---|---|
| Random | 0.04 [0.03, 0.07] | 0.11 [0.08, 0.15] | 0.15 [0.11, 0.19] | 0.46 [0.40, 0.53] | 0.35 [0.30, 0.42] (k̄=21) | 0.47 [0.41, 0.54] (k̄=40) | 0.769 [0.730, 0.806] | 68.9 |
| Dependency-only (static) | 0.09 [0.06, 0.13] | 0.19 [0.14, 0.26] | 0.24 [0.18, 0.31] | 0.55 [0.48, 0.62] | 0.43 [0.36, 0.51] (k̄=23) | 0.59 [0.52, 0.66] (k̄=43) | 0.820 [0.780, 0.854] | 43.5 |
| Function-trace-only | 0.11 [0.07, 0.15] | 0.27 [0.21, 0.33] | 0.35 [0.29, 0.42] | 0.70 [0.64, 0.77] | 0.59 [0.51, 0.66] (k̄=22) | 0.72 [0.65, 0.78] (k̄=41) | 0.885 [0.855, 0.914] | 22.8 |
| Line-coverage-only | 0.57 [0.50, 0.64] | 0.77 [0.71, 0.83] | 0.84 [0.78, 0.89] | 0.99 [0.97, 1.00] | 0.94 [0.91, 0.97] (k̄=21) | 0.96 [0.93, 0.98] (k̄=39) | 0.989 [0.982, 0.994] | 1.6 |
| Semantic-only (lexical proxy) | 0.26 [0.18, 0.33] | 0.41 [0.32, 0.49] | 0.49 [0.39, 0.59] | 0.83 [0.75, 0.90] | 0.82 [0.74, 0.89] (k̄=26) | 0.84 [0.77, 0.91] (k̄=49) | 0.943 [0.920, 0.963] | 6.0 |
| LLM-only (legacy name heuristic) | 0.08 [0.04, 0.12] | 0.18 [0.13, 0.24] | 0.23 [0.17, 0.29] | 0.56 [0.49, 0.63] | 0.47 [0.40, 0.55] (k̄=23) | 0.59 [0.52, 0.67] (k̄=44) | 0.824 [0.786, 0.860] | 43.6 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | 0.32 [0.24, 0.41] | 0.55 [0.46, 0.64] | 0.64 [0.54, 0.72] | 0.88 [0.82, 0.94] | 0.86 [0.79, 0.93] (k̄=25) | 0.90 [0.83, 0.95] (k̄=49) | 0.962 [0.942, 0.977] | 3.0 |
| **ChangeEcho v2 (line coverage, 0.30/0.35/0.35)** | 0.68 [0.58, 0.76] | 0.86 [0.79, 0.92] | 0.89 [0.83, 0.94] | 0.99 [0.97, 1.00] | 0.99 [0.96, 1.00] (k̄=23) | 0.99 [0.97, 1.00] (k̄=46) | 0.993 [0.989, 0.996] | 1.0 |
| ChangeEcho v2 + cost-aware | 0.67 [0.58, 0.77] | 0.80 [0.71, 0.88] | 0.88 [0.81, 0.94] | 0.97 [0.93, 1.00] | 0.97 [0.93, 1.00] (k̄=28) | 0.98 [0.95, 1.00] (k̄=55) | 0.989 [0.982, 0.995] | 1.0 |
| ChangeEcho v2 + diversity | 0.68 [0.58, 0.76] | 0.86 [0.79, 0.92] | 0.89 [0.83, 0.94] | 0.99 [0.97, 1.00] | 0.99 [0.96, 1.00] (k̄=23) | 0.99 [0.97, 1.00] (k̄=46) | 0.993 [0.989, 0.996] | 1.0 |
| ChangeEcho v2 + diversity + cost-aware | 0.67 [0.58, 0.77] | 0.80 [0.71, 0.88] | 0.88 [0.81, 0.94] | 0.97 [0.93, 1.00] | 0.97 [0.93, 1.00] (k̄=28) | 0.98 [0.95, 1.00] (k̄=55) | 0.989 [0.982, 0.995] | 1.0 |
| v2 minus dependency | 0.70 [0.61, 0.78] | 0.85 [0.78, 0.91] | 0.88 [0.81, 0.94] | 1.00 [1.00, 1.00] | 1.00 [0.99, 1.00] (k̄=23) | 1.00 [1.00, 1.00] (k̄=45) | 0.994 [0.992, 0.996] | 1.0 |
| v2 minus line coverage | 0.27 [0.19, 0.35] | 0.44 [0.35, 0.53] | 0.51 [0.41, 0.61] | 0.84 [0.77, 0.91] | 0.83 [0.75, 0.90] (k̄=26) | 0.85 [0.78, 0.92] (k̄=49) | 0.945 [0.921, 0.965] | 4.8 |
| v2 minus semantic | 0.54 [0.47, 0.62] | 0.77 [0.69, 0.83] | 0.85 [0.80, 0.90] | 0.98 [0.95, 1.00] | 0.94 [0.90, 0.97] (k̄=21) | 0.97 [0.94, 0.99] (k̄=40) | 0.988 [0.978, 0.994] | 1.7 |

## Regressions found per test executed (precision@k)

| Strategy | @1 | @3 | @5 | @10% |
|---|---|---|---|---|
| Random | 0.045 | 0.046 | 0.043 | 0.045 |
| Dependency-only (static) | 0.094 | 0.094 | 0.089 | 0.063 |
| Function-trace-only | 0.108 | 0.113 | 0.106 | 0.090 |
| Line-coverage-only | 0.572 | 0.490 | 0.432 | 0.215 |
| Semantic-only (lexical proxy) | 0.258 | 0.208 | 0.193 | 0.102 |
| LLM-only (legacy name heuristic) | 0.079 | 0.086 | 0.069 | 0.058 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | 0.324 | 0.251 | 0.227 | 0.117 |
| ChangeEcho v2 (line coverage, 0.30/0.35/0.35) | 0.676 | 0.535 | 0.468 | 0.192 |
| ChangeEcho v2 + cost-aware | 0.673 | 0.507 | 0.451 | 0.187 |
| ChangeEcho v2 + diversity | 0.676 | 0.535 | 0.468 | 0.192 |
| ChangeEcho v2 + diversity + cost-aware | 0.673 | 0.507 | 0.451 | 0.187 |
| v2 minus dependency | 0.696 | 0.548 | 0.469 | 0.211 |
| v2 minus line coverage | 0.269 | 0.221 | 0.196 | 0.109 |
| v2 minus semantic | 0.543 | 0.482 | 0.425 | 0.210 |

## ChangeEcho vs each baseline (paired over the same 98 mutants)

Positive difference = ChangeEcho better. W/T/L counted on detect@3.

| Baseline | ΔAPFD [95% CI] | Δdetect@3 [95% CI] | W/T/L |
|---|---|---|---|
| Random | +0.224 [+0.186, +0.264] * | +0.750 [+0.673, +0.816] * | 85/6/7 |
| Dependency-only (static) | +0.173 [+0.139, +0.213] * | +0.667 [+0.584, +0.743] * | 79/13/6 |
| Function-trace-only | +0.108 [+0.079, +0.139] * | +0.596 [+0.511, +0.672] * | 82/8/8 |
| Line-coverage-only | +0.004 [-0.002, +0.012] | +0.092 [+0.022, +0.161] * | 33/55/10 |
| Semantic-only (lexical proxy) | +0.050 [+0.030, +0.073] * | +0.456 [+0.366, +0.547] * | 55/43/0 |
| LLM-only (legacy name heuristic) | +0.169 [+0.133, +0.207] * | +0.681 [+0.603, +0.754] * | 81/10/7 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | +0.032 [+0.017, +0.050] * | +0.314 [+0.230, +0.398] * | 37/61/0 |
| ChangeEcho v2 + cost-aware | +0.004 [-0.001, +0.010] | +0.066 [+0.022, +0.120] * | 8/88/2 |
| ChangeEcho v2 + diversity | +0.000 [+0.000, +0.000] | +0.000 [+0.000, +0.000] | 0/98/0 |
| ChangeEcho v2 + diversity + cost-aware | +0.004 [-0.001, +0.010] | +0.066 [+0.022, +0.120] * | 8/88/2 |
| v2 minus dependency | -0.001 [-0.004, +0.000] | +0.010 [+0.000, +0.031] | 1/97/0 |
| v2 minus line coverage | +0.048 [+0.030, +0.070] * | +0.423 [+0.339, +0.513] * | 51/47/0 |
| v2 minus semantic | +0.006 [+0.001, +0.015] * | +0.095 [+0.029, +0.163] * | 30/57/11 |

`*` = 95% CI excludes zero.

## Detect@3 by mutation kind

| Strategy | arithmetic (n=9) | boolean_logic (n=8) | comparison_boundary (n=16) | comparison_negation (n=6) | constant (n=53) | negation_removal (n=6) |
|---|---|---|---|---|---|---|
| Random | 0.16 | 0.16 | 0.11 | 0.10 | 0.11 | 0.03 |
| Dependency-only (static) | 0.16 | 0.54 | 0.20 | 0.10 | 0.14 | 0.35 |
| Function-trace-only | 0.24 | 0.44 | 0.12 | 0.12 | 0.30 | 0.28 |
| Line-coverage-only | 0.90 | 0.70 | 0.37 | 0.68 | 0.88 | 0.88 |
| Semantic-only (lexical proxy) | 0.33 | 0.42 | 0.31 | 0.50 | 0.40 | 0.67 |
| LLM-only (legacy name heuristic) | 0.60 | 0.29 | 0.11 | 0.10 | 0.13 | 0.13 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | 0.49 | 0.56 | 0.38 | 0.50 | 0.60 | 0.67 |
| ChangeEcho v2 (line coverage, 0.30/0.35/0.35) | 0.67 | 0.97 | 0.66 | 1.00 | 0.95 | 0.67 |
| ChangeEcho v2 + cost-aware | 0.67 | 0.50 | 0.56 | 1.00 | 0.92 | 0.67 |
| ChangeEcho v2 + diversity | 0.67 | 0.97 | 0.66 | 1.00 | 0.95 | 0.67 |
| ChangeEcho v2 + diversity + cost-aware | 0.67 | 0.50 | 0.56 | 1.00 | 0.92 | 0.67 |
| v2 minus dependency | 0.67 | 0.97 | 0.66 | 1.00 | 0.93 | 0.67 |
| v2 minus line coverage | 0.33 | 0.56 | 0.38 | 0.50 | 0.42 | 0.67 |
| v2 minus semantic | 0.67 | 0.86 | 0.44 | 0.68 | 0.87 | 0.87 |

## Caveats

- Mutants are synthetic single-token changes; they approximate but are not real regressions.
- The semantic signal here is an offline lexical proxy, not an LLM. v2 weights were not tuned on this data (same 0.30/0.35/0.35 as v1). Re-run with `--semantic gemini` for the GenAI claim.
- 'Legacy name heuristic' keyword-matches test names; any strength it shows on a benchmark designed around those names is leakage, not generalisation.
- Results come from one project; conclusions need several projects (see roadmap).
