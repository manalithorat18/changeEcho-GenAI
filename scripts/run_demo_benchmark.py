"""Run the offline ChangeEcho benchmark on the bundled demo project and show where the report is.

    python scripts/run_demo_benchmark.py                 # ~10-20 seconds, no network, no Docker
    python scripts/run_demo_benchmark.py --max-mutants 40 --out out/quick

Any other argument is passed through to ``python -m src.benchmark.cli run`` (for example ``--semantic gemini``).
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=str(ROOT / "out" / "shop_demo"))
    parser.add_argument("--max-mutants", default="80")
    args, passthrough = parser.parse_known_args(argv)
    out = Path(args.out).resolve()
    command = [
        sys.executable, "-m", "src.benchmark.cli", "run",
        "--project", str(ROOT / "examples" / "shop_demo"), "--src", "shop",
        "--out", str(out), "--max-mutants", str(args.max_mutants), "--workers", "2",
        *passthrough,
    ]
    code = subprocess.call(command, cwd=ROOT)
    if code == 0:
        print(f"\nReport written to: {out / 'report.md'}\nRaw per-mutant results: {out / 'results.json'}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
