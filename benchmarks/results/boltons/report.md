# ChangeEcho benchmark report

- Project: `/tmp/proj/boltons-26.2.0`  |  seed 1  |  semantic signal: **lexical-proxy**
- Test pool: 519 baseline-passing tests (of 519); full-suite runtime 1.97s
- Mutants: **49 killed** (used for ranking), 50 survived (equivalent or untested - excluded), 0 timed out, 1 invalid
- Failing tests per killed mutant: median 2, max 45
- Ground truth = tests that pass on baseline and fail/error on the mutant (full suite run). Selection uses only baseline traces + the diff, never mutant results.

## Detection rate at a fixed test budget (mean, 95% bootstrap CI)

`detect@k` = share of mutants whose regression is caught by at least one of the top-k ranked tests.

| Strategy | detect@1 (k=1) | detect@3 (k=3) | detect@5 (k=5) | detect@10% (k=52) | detect@5%t (mean k shown) | detect@10%t (mean k shown) | APFD | median first-fail rank |
|---|---|---|---|---|---|---|---|---|
| Random | 0.01 [0.00, 0.02] | 0.03 [0.01, 0.04] | 0.03 [0.01, 0.05] | 0.30 [0.22, 0.38] | 0.28 [0.21, 0.35] (k̄=58) | 0.33 [0.27, 0.41] (k̄=81) | 0.693 [0.643, 0.742] | 129.8 |
| Dependency-only (static) | 0.41 [0.30, 0.52] | 0.63 [0.50, 0.76] | 0.67 [0.55, 0.80] | 0.80 [0.69, 0.90] | 0.77 [0.66, 0.86] (k̄=55) | 0.80 [0.70, 0.89] (k̄=80) | 0.923 [0.878, 0.963] | 2.9 |
| Function-trace-only | 0.48 [0.38, 0.58] | 0.73 [0.62, 0.83] | 0.81 [0.71, 0.91] | 0.92 [0.84, 0.98] | 0.89 [0.81, 0.95] (k̄=55) | 0.90 [0.83, 0.96] (k̄=76) | 0.966 [0.935, 0.990] | 1.7 |
| Line-coverage-only | 0.74 [0.65, 0.83] | 0.95 [0.90, 0.99] | 0.98 [0.95, 1.00] | 1.00 [1.00, 1.00] | 0.97 [0.93, 1.00] (k̄=55) | 0.97 [0.93, 1.00] (k̄=77) | 0.998 [0.997, 0.999] | 1.1 |
| Semantic-only (lexical proxy) | 0.43 [0.29, 0.57] | 0.66 [0.53, 0.78] | 0.78 [0.65, 0.88] | 0.94 [0.88, 1.00] | 0.88 [0.78, 0.96] (k̄=35) | 0.90 [0.82, 0.98] (k̄=48) | 0.972 [0.938, 0.992] | 2.0 |
| LLM-only (legacy name heuristic) | 0.07 [0.01, 0.14] | 0.32 [0.20, 0.44] | 0.33 [0.21, 0.46] | 0.55 [0.44, 0.66] | 0.59 [0.47, 0.70] (k̄=74) | 0.63 [0.52, 0.74] (k̄=101) | 0.808 [0.749, 0.865] | 52.4 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | 0.57 [0.44, 0.70] | 0.87 [0.77, 0.95] | 0.92 [0.84, 0.98] | 0.98 [0.94, 1.00] | 0.98 [0.94, 1.00] (k̄=39) | 0.98 [0.94, 1.00] (k̄=53) | 0.993 [0.986, 0.997] | 1.0 |
| **ChangeEcho v2 (line coverage, 0.30/0.35/0.35)** | 0.77 [0.65, 0.88] | 0.98 [0.94, 1.00] | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] (k̄=39) | 1.00 [1.00, 1.00] (k̄=53) | 0.998 [0.998, 0.999] | 1.0 |
| ChangeEcho v2 + cost-aware | 0.73 [0.61, 0.86] | 0.90 [0.80, 0.98] | 0.94 [0.86, 1.00] | 0.98 [0.94, 1.00] | 0.98 [0.94, 1.00] (k̄=156) | 0.98 [0.94, 1.00] (k̄=214) | 0.993 [0.985, 0.998] | 1.0 |
| ChangeEcho v2 + diversity | 0.77 [0.65, 0.88] | 0.99 [0.98, 1.00] | 0.99 [0.98, 1.00] | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] (k̄=35) | 1.00 [1.00, 1.00] (k̄=50) | 0.998 [0.998, 0.999] | 1.0 |
| ChangeEcho v2 + diversity + cost-aware | 0.73 [0.61, 0.86] | 0.92 [0.84, 0.98] | 0.94 [0.86, 1.00] | 0.98 [0.94, 1.00] | 0.98 [0.94, 1.00] (k̄=153) | 0.98 [0.94, 1.00] (k̄=214) | 0.994 [0.985, 0.998] | 1.0 |
| v2 minus dependency | 0.74 [0.62, 0.86] | 0.98 [0.93, 1.00] | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] (k̄=38) | 1.00 [1.00, 1.00] (k̄=51) | 0.998 [0.998, 0.999] | 1.0 |
| v2 minus line coverage | 0.54 [0.41, 0.68] | 0.79 [0.66, 0.90] | 0.88 [0.78, 0.96] | 0.96 [0.90, 1.00] | 0.92 [0.84, 0.98] (k̄=39) | 0.95 [0.88, 1.00] (k̄=53) | 0.988 [0.980, 0.995] | 1.0 |
| v2 minus semantic | 0.74 [0.64, 0.83] | 0.96 [0.91, 1.00] | 0.98 [0.95, 1.00] | 1.00 [1.00, 1.00] | 0.98 [0.96, 1.00] (k̄=57) | 0.98 [0.96, 1.00] (k̄=76) | 0.998 [0.997, 0.999] | 1.0 |

## Regressions found per test executed (precision@k)

| Strategy | @1 | @3 | @5 | @10% |
|---|---|---|---|---|
| Random | 0.010 | 0.009 | 0.007 | 0.009 |
| Dependency-only (static) | 0.408 | 0.341 | 0.281 | 0.066 |
| Function-trace-only | 0.476 | 0.407 | 0.347 | 0.081 |
| Line-coverage-only | 0.743 | 0.591 | 0.487 | 0.091 |
| Semantic-only (lexical proxy) | 0.429 | 0.356 | 0.288 | 0.057 |
| LLM-only (legacy name heuristic) | 0.067 | 0.151 | 0.143 | 0.025 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | 0.571 | 0.503 | 0.428 | 0.084 |
| ChangeEcho v2 (line coverage, 0.30/0.35/0.35) | 0.767 | 0.630 | 0.498 | 0.090 |
| ChangeEcho v2 + cost-aware | 0.735 | 0.585 | 0.465 | 0.088 |
| ChangeEcho v2 + diversity | 0.767 | 0.627 | 0.488 | 0.079 |
| ChangeEcho v2 + diversity + cost-aware | 0.735 | 0.585 | 0.457 | 0.078 |
| v2 minus dependency | 0.739 | 0.622 | 0.493 | 0.091 |
| v2 minus line coverage | 0.545 | 0.450 | 0.373 | 0.073 |
| v2 minus semantic | 0.741 | 0.596 | 0.496 | 0.091 |

## ChangeEcho vs each baseline (paired over the same 49 mutants)

Positive difference = ChangeEcho better. W/T/L counted on detect@3.

| Baseline | ΔAPFD [95% CI] | Δdetect@3 [95% CI] | W/T/L |
|---|---|---|---|
| Random | +0.305 [+0.256, +0.355] * | +0.953 [+0.904, +0.984] * | 48/1/0 |
| Dependency-only (static) | +0.075 [+0.035, +0.120] * | +0.349 [+0.227, +0.471] * | 23/26/0 |
| Function-trace-only | +0.032 [+0.009, +0.063] * | +0.251 [+0.145, +0.357] * | 21/27/1 |
| Line-coverage-only | +0.000 [-0.000, +0.001] | +0.033 [-0.002, +0.076] | 6/42/1 |
| Semantic-only (lexical proxy) | +0.027 [+0.006, +0.061] * | +0.320 [+0.198, +0.453] * | 17/32/0 |
| LLM-only (legacy name heuristic) | +0.190 [+0.134, +0.249] * | +0.663 [+0.533, +0.784] * | 34/15/0 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | +0.006 [+0.001, +0.012] * | +0.112 [+0.037, +0.208] * | 7/42/0 |
| ChangeEcho v2 + cost-aware | +0.005 [+0.000, +0.014] * | +0.082 [+0.020, +0.163] * | 4/45/0 |
| ChangeEcho v2 + diversity | +0.000 [-0.000, +0.000] | -0.012 [-0.061, +0.024] | 1/47/1 |
| ChangeEcho v2 + diversity + cost-aware | +0.005 [-0.000, +0.013] | +0.061 [-0.020, +0.143] | 4/44/1 |
| v2 minus dependency | +0.000 [-0.000, +0.000] | +0.004 [+0.000, +0.012] | 1/48/0 |
| v2 minus line coverage | +0.010 [+0.003, +0.019] * | +0.194 [+0.088, +0.312] * | 11/38/0 |
| v2 minus semantic | +0.000 [-0.000, +0.001] | +0.020 [+0.000, +0.051] | 2/47/0 |

`*` = 95% CI excludes zero.

## Detect@3 by mutation kind

| Strategy | arithmetic (n=6) | boolean_logic (n=11) | comparison_boundary (n=6) | comparison_negation (n=10) | constant (n=5) | negation_removal (n=11) |
|---|---|---|---|---|---|---|
| Random | 0.00 | 0.02 | 0.00 | 0.04 | 0.04 | 0.05 |
| Dependency-only (static) | 0.63 | 0.68 | 0.60 | 0.63 | 0.32 | 0.74 |
| Function-trace-only | 0.68 | 0.77 | 0.72 | 0.67 | 0.72 | 0.77 |
| Line-coverage-only | 1.00 | 0.94 | 0.92 | 0.95 | 1.00 | 0.92 |
| Semantic-only (lexical proxy) | 0.33 | 0.82 | 0.78 | 0.60 | 0.60 | 0.69 |
| LLM-only (legacy name heuristic) | 0.10 | 0.67 | 0.17 | 0.10 | 0.46 | 0.29 |
| ChangeEcho v1 (function trace, 0.30/0.35/0.35) | 0.83 | 0.91 | 0.92 | 0.80 | 1.00 | 0.82 |
| ChangeEcho v2 (line coverage, 0.30/0.35/0.35) | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.91 |
| ChangeEcho v2 + cost-aware | 1.00 | 0.91 | 0.67 | 1.00 | 1.00 | 0.82 |
| ChangeEcho v2 + diversity | 1.00 | 1.00 | 0.93 | 1.00 | 1.00 | 1.00 |
| ChangeEcho v2 + diversity + cost-aware | 1.00 | 0.91 | 0.67 | 1.00 | 1.00 | 0.91 |
| v2 minus dependency | 1.00 | 0.98 | 1.00 | 1.00 | 1.00 | 0.91 |
| v2 minus line coverage | 0.83 | 0.82 | 0.92 | 0.70 | 0.80 | 0.73 |
| v2 minus semantic | 1.00 | 0.95 | 1.00 | 0.95 | 1.00 | 0.91 |

## Caveats

- Mutants are synthetic single-token changes; they approximate but are not real regressions.
- The semantic signal here is an offline lexical proxy, not an LLM. v2 weights were not tuned on this data (same 0.30/0.35/0.35 as v1). Re-run with `--semantic gemini` for the GenAI claim.
- 'Legacy name heuristic' keyword-matches test names; any strength it shows on a benchmark designed around those names is leakage, not generalisation.
- Results come from one project; conclusions need several projects (see roadmap).
