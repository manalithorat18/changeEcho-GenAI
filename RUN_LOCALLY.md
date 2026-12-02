# Run and check these changes locally

Everything below works offline. **Docker is optional** - only needed for the "run tests in the sandbox" features.

## 1. Set up (Windows PowerShell)

```powershell
cd ChangeEcho
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```
macOS / Linux: `source .venv/bin/activate` instead of the activate line.
(The `.venv` that was inside your original zip was removed on purpose: a Windows venv can't be reused elsewhere.
If you still have your old one, it works too.)

## 2. Run the tests - expect everything green

```powershell
python -m pytest tests examples -q
```
Expected: **all tests pass** (145 at the time of writing, including the 53 tests of the demo project). New test files: `tests/test_benchmark.py`, `tests/test_line_coverage.py`.

## 3. See the benchmark work (about 15 seconds)

```powershell
python scripts/run_demo_benchmark.py
```
This mutates the bundled `examples/shop_demo` project (53 tests), runs its suite on every mutant to learn which tests
*really* catch each bug, and compares test-selection strategies. Open `out\shop_demo\report.md`.
What to look for:
- the **ChangeEcho v2** row versus **Random**, **Dependency-only**, **Line-coverage-only**, **Semantic-only**;
- the **ChangeEcho vs each baseline** table (`*` = confidence interval excludes zero);
- the **mutation kind** table and the **Caveats** at the bottom.

Pre-generated reports from real open-source libraries are in `benchmarks/results/` (`cachetools`, `boltons`, `shop_demo`).

Run it on your own project:
```powershell
python -m src.benchmark.cli run --project C:\path\to\project --src package_dir --out out\mine --max-mutants 100 --workers 2
```
(`--python` must point at an interpreter that has the project's own test dependencies installed. Mutants execute project
code on your machine - use a container for code you don't trust.)

## 4. Try the dashboard (no Docker needed for analysis)

```powershell
python -m dashboard.server
```
Open http://127.0.0.1:8000, **Create account**, then upload `ChangeEcho_Modified.zip` as the project and
`ChangeEcho_Baseline.zip` as the baseline. You should see the changed function (`is_eligible`), the ranked tests,
and a warning that no execution traces exist yet. The report page has a new **Collect coverage** button; without Docker it
is disabled / answers that the sandbox is unavailable - by design, uploaded code is never run on the host.

### Optional: the full line-coverage flow with Docker
```powershell
docker build -t changeecho-pytest changeecho-test-image
$env:CHANGEECHO_SANDBOX_IMAGE = "changeecho-pytest:latest"
python -m dashboard.server
```
In the report: **Collect coverage** (runs the suite in batches of 100 tests, up to 1000) -> **Refresh ranking with collected
coverage**. The ranking now rewards tests that executed the exact changed lines, and `coverage_signal.mode` in the
report becomes `line`. This end-to-end Docker path is the one part I could not run myself - tell me if it misbehaves.

## 5. Where the changes are

| What | Where |
|---|---|
| Full change log | `CHANGES.md` |
| Every line changed vs your original zip | `changes.patch` |
| Benchmark harness | `src/benchmark/` |
| Line-level coverage logic (shared) | `src/coverage_signal.py` |
| Sandbox plugin that records lines | `src/sandbox_pytest_plugin.py` |
| Dashboard API / UI changes | `dashboard/project_api.py`, `dashboard/web/report.{html,js}` |
| Bug fixes | `src/dependency_analyzer.py`, `src/test_runner.py`, `src/change_analyzer.py` |
| Demo project | `examples/shop_demo/` |

## 6. Troubleshooting
- `python` not found on Windows: use `py -3` instead.
- Benchmark prints `fewer than 5 passing baseline tests`: the project's own suite must pass before mutating it.
- Port 8000 busy: `python -m uvicorn dashboard.server:app --port 8010`.
- Original CLI demo still works: `python main.py --mutate --evaluate --budget 3`, then `python main.py --revert`.
