# ChangeEcho: GenAI Change Impact Analysis & Smart Regression Testing

**ChangeEcho** is a Generative AI-powered regression testing and change impact analysis platform. It predicts the hidden ripple effects of code modifications across interconnected software systems and selects a minimal, prioritized regression test suite by unifying three signals:
1. **Software Dependency Graphs (Static Analysis):** Traces caller-callee chains and AST blast radius.
2. **Execution Traces (Dynamic Analysis):** Maps runtime test executions to exercised functions.
3. **GenAI Semantic Reasoning (LLM Analysis):** Evaluates Git diffs to detect boundary mutations, edge cases, and workflow risks.

---

## 🎯 Short Problem Statement

> **"In interconnected software systems, changing even a single line of code can trigger hidden regression bugs across multiple features. Running all tests is too slow and expensive, while testing only the modified function misses downstream failures."**

### The Core Idea:
$$\text{ChangeEcho} = \text{Change Impact Analysis} + \text{GenAI Reasoning} + \text{Smart Regression Testing}$$

It answers three critical engineering questions:
1. **What did the developer change?** (Git diff + AST parser)
2. **Which other functions and user workflows could be affected?** (Call graph + runtime traces)
3. **What is the smallest, most useful set of tests to run first?** (Tri-signal fusion prioritizer)

---

## 🏗️ Architecture & Tri-Signal Fusion

```
      +--------------------+      +--------------------+      +--------------------+
      |  Dependency Graph  |      |  Execution Traces  |      |   GenAI Reasoning  |
      | (Static AST/Graph) |      | (Runtime Tracer)   |      |  (Gemini / LLM)    |
      +---------+----------+      +---------+----------+      +---------+----------+
                |                           |                           |
                | [Graph Proximity]         | [Execution Hits]          | [Semantic Risk]
                v                           v                           v
              +-----------------------------------------------------------+
              |           ChangeEcho Tri-Signal Fusion Engine             |
              |   Score = w_dep * S_dep + w_trace * S_trace + w_llm * S_llm |
              +-----------------------------+-----------------------------+
                                            |
                                            v
                            +-------------------------------+
                            | Minimal Prioritized Test Suite|
                            +---------------+---------------+
                                            |
                                            v
                            +-------------------------------+
                            |   Pytest Runner & Reporter    |
                            | (CLI, JSON, Interactive HTML) |
                            +-------------------------------+
```

---

## 📁 Repository Structure

```
ChangeEcho/
├── src/
│   ├── change_analyzer.py         # Git diff parser & AST operator mutation detector
│   ├── dependency_analyzer.py     # Static AST call-graph generator (NetworkX)
│   ├── trace_analyzer.py          # Dynamic runtime test tracer (sys.settrace)
│   ├── llm_reasoner.py            # GenAI semantic reasoner (Gemini + offline fallback)
│   ├── test_selector.py           # Tri-signal fusion engine & baseline selectors
│   ├── test_runner.py             # Isolated Pytest executor & regression detector
│   ├── report_generator.py        # CLI tables, JSON artifacts, and responsive HTML report
│   ├── evaluator.py               # Comparative benchmark evaluator
│   └── config.py                  # Signal weights and selection thresholds
├── examples/
│   └── placement_portal/          # Canonical benchmark project from specification
│       ├── models.py              # Student, Company, Application models
│       ├── eligibility.py         # is_eligible() with seeded boundary regression
│       ├── workflows.py           # submit_application(), get_eligible_students()
│       └── tests/test_placement.py# Unit, boundary, workflow, and unrelated tests
├── tests/
│   └── test_changeecho.py         # Unit tests verifying ChangeEcho modules
├── dashboard/
│   └── app.py                     # Interactive Streamlit dashboard
├── reports/                       # Generated HTML and JSON impact reports
├── main.py                        # Unified CLI entry point
├── pytest.ini
└── requirements.txt
```

---

## 🚀 Quick Start Guide

> New here? **`RUN_LOCALLY.md`** has a step-by-step checklist for trying the latest changes (tests, offline benchmark demo, dashboard).

### 1. Setup Virtual Environment & Dependencies
```powershell
# Create virtual environment
python -m venv .venv
.venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Run ChangeEcho Demonstration (CLI)
Apply the canonical boundary mutation (`>=` to `>`) and run the full pipeline:
```powershell
python main.py --mutate --evaluate --budget 3
```

To revert back to clean baseline:
```powershell
python main.py --revert
```

### 3. Launch the Change Impact Dashboard
```powershell
python -m dashboard.server
```
Open `http://127.0.0.1:8000` to upload project ZIPs, compare public GitHub refs, or analyze a Git diff with project context. After analysis, ChangeEcho opens a separate report page with task-focused navigation; report links remain available while the dashboard server keeps that analysis session active. The **Impact** view maps changed functions to their callers and potential workflows, then explains what changed, what might break, why it matters, and which prioritized tests or suggested scenarios to review. The **Test selection** view ranks existing tests by combined risk and relevance; use **Run selected tests** to run that ranked suite in the configured network-disabled Docker sandbox. When a baseline project was provided, **Compare baseline vs modified** checks the selected tests, while **Benchmark selectors** runs the full common test suite on both versions to derive confirmed regressions and compare selector recall without manually supplied ground truth. The **Verification and release risk** panel separates confirmed baseline regressions from modified-only failures, untested tests/workflows, and predicted risks. Its recommendations are evidence-based and do not claim release safety.

The GitHub Actions workflow at `.github/workflows/changeecho-pr.yml` runs for non-draft pull requests. It analyzes the base and head commits, compares the full common test suite in a network-disabled Docker sandbox, and also runs tests added only on the pull request. Confirmed regressions and failing PR-only tests fail the check; the workflow summary and downloadable JSON report show the results. The runner must provide Docker, and this analysis is bounded by the project intake and full-suite test limits.

The dashboard requires a local account. On the first visit, choose **Create account** and register with an email address and a password of at least 8 characters; registration signs you in and opens the workspace. On later visits, choose **Sign in**. Sign out from the workspace or report header. Password reset and external identity providers are not configured.

Accounts and revocable server-side sessions are stored in SQLite at `~/.changeecho/auth.sqlite3` (on Windows, under your user profile). Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes; browser cookies contain opaque session tokens and are marked HttpOnly and SameSite=Lax. To select a different database location, set `CHANGEECHO_AUTH_DB_PATH` before starting the server. This is a local dashboard account system, not a substitute for a managed identity provider when exposing the service to the public internet; use HTTPS and protect the database file in any shared deployment.

For a restricted preview, set `CHANGEECHO_ALLOWED_SIGNUP_EMAILS` to a comma-separated allowlist of account emails and set `CHANGEECHO_SIGNUP_INVITE_CODE` to a private code. Signup requires both the code and an allowed email; if an allowlist is configured without a code, signup fails closed. Keep the invite code in the hosting provider's secret environment-variable settings and share it only with intended users. When both settings are unset, signup remains open for local development.

The current project intake supports Python AST analysis. For ZIP input, provide the changed project and either a baseline ZIP or a unified Git diff. GitHub input compares public refs; private repository authentication is not configured. Reports call out missing tests, traces, parse issues, and unsupported changed files instead of treating them as analyzed.

Uploaded project code is not executed on the host. For local test execution, configure a prebuilt Docker image that contains `pytest` and the project's test dependencies, then start the dashboard:
```powershell
$env:CHANGEECHO_SANDBOX_IMAGE = "my-python-test-image:latest"
python -m dashboard.server
```
Tests run with networking disabled, a read-only project mount, and container resource limits. If Docker or the configured image is unavailable, ChangeEcho reports that execution was skipped. For supported comparison-boundary changes, simple guard-condition changes, and literal return-value changes, the report may include an executable pytest proposal with inputs, expected behavior, and reasoning when those details can be inferred safely. Proposals remain drafts until approved or rejected; only approved proposals can run in the sandbox. Use **Compare approved proposals against baseline** to run the same generated tests on both project trees and distinguish confirmed regressions from failures that also occur on the baseline. The Test Verification Agent classifies observed outcomes, while the Release Risk Agent combines them with predicted risks and uncovered tests; predictions are not reported as observed failures, and passing tests do not prove a release is safe.

For the Render deployment, public GitHub projects can instead use the free GitHub Actions runner. Create a fine-grained GitHub token restricted to the ChangeEcho repository with **Actions: Read and write**, then add it to Render as the secret environment variable `CHANGEECHO_GITHUB_ACTIONS_TOKEN`. Do not put the token in source code or send it through the dashboard. The workflow `.github/workflows/changeecho-public-tests.yml` accepts public repository URLs and refs, builds a temporary Docker image, runs the requested test operation in the existing network-disabled sandbox, and returns a short-lived result artifact. The dashboard polls asynchronously so a GitHub job does not occupy a Render request until it finishes. This hosted path intentionally does not run ZIP uploads or private repositories; they remain available only through a local Docker setup. GitHub Actions free usage limits and repository policies still apply.

---

## 📊 Comparative Evaluation Results

The legacy `--evaluate` comparison reports observed test failures. Regression recall and a winning strategy are shown only when you provide test IDs verified to pass on the baseline and fail on the changed code (for example, `--known-regression-tests test_exact_cgpa_boundary,test_application_submission_boundary`). Without that ground truth, the report does not label failures as regressions or declare a winner. For multi-project mutation testing with generated baseline-versus-mutant ground truth, see the `src/benchmark/` workflow below.

---

## Mutation Benchmark (multi-project, ground-truth regressions)

The legacy comparison is limited to the hand-seeded Placement Portal mutation and should not be treated as a general
benchmark. `src/benchmark/` evaluates test selection on real projects instead:

1. **Mutate** - single-token, single-line mutations (comparison boundary/negation, arithmetic, boolean logic, negation removal, constants), sampled round-robin across kinds with a fixed seed.
2. **Ground truth** - run the *full* suite on the baseline and on every mutant; a regression is a test that passes on baseline and fails/errors on the mutant. Undetected mutants are excluded and counted.
3. **Select** - every strategy ranks tests using only the diff and *baseline* traces/coverage: Random, Dependency-only, Function-trace-only, Line-coverage-only, Semantic-only, the legacy name-keyword "LLM-only", ChangeEcho v1 (function trace) and v2 (changed-line coverage), v2 + diversity / cost-aware variants, and leave-one-signal-out ablations.
4. **Score** - detect@k, precision@k, APFD, first-failure rank, runtime-budget detection, 95% bootstrap CIs, paired differences, win/tie/loss.

```
python -m src.benchmark.cli run --project path/to/project --src package_dir --out out/myproj --max-mutants 100 --workers 2
python -m src.benchmark.cli rebaseline --out out/myproj      # refresh coverage without re-running mutants
python -m src.benchmark.cli evaluate --out out/myproj --budgets 1,3,5,10%,5%t --semantic lexical   # or gemini
```

Results for `cachetools` (98 killed mutants) and `boltons` (49) are in `benchmarks/results/<project>/report.md`.
Summary (detect@3, share of mutants caught by the 3 top-ranked tests): Random 0.11/0.03, Dependency-only 0.19/0.63,
Line-coverage-only 0.77/0.95, **ChangeEcho v2 0.86/0.98**, ChangeEcho v1 0.55/0.87 (cachetools/boltons).

What the data supports - and what it does not:
- Changed-line coverage is the dominant signal. Fusion adds a small gain over it (significant for detect@3 on cachetools, not on boltons); the semantic signal mainly breaks ties among tests that cover the changed line.
- The dependency signal contributes nothing measurable (removing it changes nothing).
- Diversity re-ranking and cost-aware scoring did not help and are **not** enabled by default.
- The default semantic signal is an offline lexical proxy, **not an LLM**; run `--semantic gemini` (needs `GEMINI_API_KEY`) to test the GenAI claim. The legacy name-keyword heuristic is included only to show its benchmark leakage.
- Mutants are synthetic and only two projects were run. Mutants execute project code on the host; use a container for untrusted projects.

### Line-level coverage in the dashboard

The sandbox plugin (`src/sandbox_pytest_plugin.py`) now records, per test, the executed line ranges of project source files
in addition to function names. After a coverage run, tests are ranked by whether they executed the *exact lines the diff
touches* (`src/coverage_signal.py`), which the benchmark shows is the strongest single signal. In the report's Tests tab,
**Collect coverage** runs the discovered suite once in the sandbox (`POST /api/project/collect-coverage`, batches of 100 tests, up to 1000),
then **Refresh ranking with collected evidence** re-scores. Function traces and coverage from the modified tree are matched to the changed code
line numbers; baseline coverage would use old-side numbers (`changed_lines_from_diff(diff, side=...)`). Traces and
coverage from separate runs are now merged instead of overwritten. Without coverage the ranking falls back to the
previous function-level behaviour.
