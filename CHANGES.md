# Changes in this version

`changes.patch` = unified diff against the original upload, excluding the generated `benchmarks/results/*/results.json` data files.

## New: mutation benchmark harness (`src/benchmark/`)
- `mutator.py` - textual one-line mutations, seeded and kind-balanced sampling, real unified diffs.
- `probe_plugin.py` / `runner.py` - pytest plugin recording outcomes, durations, executed functions and executed
  line ranges (`trace=none|calls|lines`; mutant runs use `none` for speed).
- `signals.py` - static dependency score, function-trace score, **changed-line coverage score**, lexical semantic
  proxy (no test-name leakage), legacy name heuristic (kept only to measure leakage), optional Gemini adapter.
- `strategies.py`, `metrics.py`, `report.py`, `cli.py` - 14 strategies incl. ablations, detect@k / precision@k /
  APFD / runtime-budget metrics, bootstrap CIs, paired comparisons, markdown report. Commands: `build`, `rebaseline`, `evaluate`, `run`.
- `benchmarks/results/{cachetools,boltons}/` - generated reports and raw per-mutant results.

## Product code
- `src/test_selector.py`: added `diversity_rerank`, `cost_adjust`, `prefix_within_time`, `default_group_key`
  (opt-in helpers; benchmark shows no gain, so defaults are unchanged).

## Bug fixes
- `src/dependency_analyzer.py`: excluded-folder check used *absolute* path parts, so a project located under any
  folder named `tests` or starting with `.` analyzed zero files. Now judged relative to the project root.
- `src/test_runner.py`: hard-coded `.venv/Scripts/python.exe` (Windows only), which made every test run fail with
  "Exec format error" on Linux/macOS when a Windows venv was present (this was the one failing test, not Docker).
  Now uses the venv interpreter only if it exists and is executable on this OS.
- `src/change_analyzer.py`: `lstrip("b/")` stripped characters, not a prefix (`boltons/x.py` -> `oltons/x.py`) when a
  diff had no `+++` header. Now `removeprefix`.

## Dashboard: line-level coverage (new in this iteration)
- `src/coverage_signal.py` (new): `changed_lines_from_diff(diff, side="old"|"new")` and `line_scores(...)`, shared by the
  dashboard and the benchmark. Replacements, pure insertions and deletions are anchored correctly; coverage recorded on
  the baseline tree uses old-side numbers, on the modified tree new-side numbers.
- `src/sandbox_pytest_plugin.py`: also records executed line ranges for non-test source files (`lines` in the payload;
  `traces` format unchanged). Workspace root configurable via `CHANGEECHO_WORKSPACE`.
- `dashboard/project_api.py`:
  - `analyze_project` scores tests by changed-line coverage when available (adds `coverage_signal` to the report and a
    warning when traces cover only part of the suite); falls back to function-level traces otherwise.
  - The sandbox result line is now captured separately from the truncated display output - previously a large result
    (>~6 KB) was cut and **all traces were silently lost**.
  - Traces/lines from successive runs are merged (they used to be replaced, so running a subset discarded earlier data).
  - Container-supplied coverage is validated (`_clean_line_payload`).
  - New `POST /api/project/collect-coverage` (login + ownership enforced). Runs the suite in batches of 100 tests, each in
    its own container, up to 1000 tests; stops cleanly (keeping what it collected) if the sandbox fails mid-way.
- `dashboard/web/report.{html,js}`: "Collect coverage" button.
- `src/project_intake.py`: `ProjectContext.lines`.
- Tests: `tests/test_line_coverage.py` (13). Each new behavior was mutation-checked (disabling it makes a test fail).
- **Not verified:** a real Docker sandbox run (no Docker here). The plugin was run for real in a subprocess and the
  Docker call is covered with fakes, as in the existing tests.

## Demo + local checking (latest iteration)
- `examples/shop_demo/` (new): 4-module shop codebase with a 53-test suite for offline benchmark demos.
- `scripts/run_demo_benchmark.py` (new): one command to run the benchmark on the demo and print the report path.
- `RUN_LOCALLY.md` (new): step-by-step local verification guide. `benchmarks/results/shop_demo/` holds a sample run.
- Batched coverage collection (see above), with tests for batching, caps, mid-way failure and pass-through of "unavailable".
- Verified against a live `uvicorn` server: signup -> ZIP upload -> analysis -> report page -> collect-coverage (safe "unavailable").
- Demo-project results are illustrative (the project and tests were written for the demo), not evidence of general performance.

## Housekeeping
- `requirements.txt` rewritten as UTF-8 direct dependencies (the old file was UTF-16 and omitted `fastapi`/`uvicorn`);
  the original freeze is kept as `requirements-lock.txt`.
- README: new benchmark section with scoped claims.
- Tests: 46 -> 78 (`tests/test_benchmark.py`, `tests/test_line_coverage.py`); all pass, also in a fresh venv from `requirements.txt`.

## Not done / next
- Verify the dashboard coverage flow against a real Docker image.
- Pre-collect *baseline* coverage automatically at intake (so the first ranking already has the line signal).
- Run `--semantic gemini` to evaluate the GenAI claim; add more projects and real-bug datasets (BugsInPy).
- Qualified-name call graph (dependency analyzer still keys functions by bare name).
