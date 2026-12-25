"""Run every check of the project, without modifying any file.

The linter and the format check run only in CI, because Ruff is a native
executable (see docs/workflow.md). Every check runs even if another one fails.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

RUFF_CHECKS = {
    "lint": ["-m", "ruff", "check", "."],
    "format": ["-m", "ruff", "format", "--diff", "."],
}
TESTS = {"tests": [str(ROOT / "scripts" / "run_tests.py")]}


def main() -> int:
    in_ci = os.environ.get("CI") == "true"  # set by GitHub Actions
    checks = {**RUFF_CHECKS, **TESTS} if in_ci else TESTS

    failed = []
    for name, arguments in checks.items():
        print(f"== {name}", flush=True)
        if subprocess.run([sys.executable, *arguments], check=False, cwd=ROOT).returncode != 0:
            failed.append(name)

    print("== summary")
    if not in_ci:
        print(f"skipped, they run only in CI: {', '.join(RUFF_CHECKS)}")
    print(f"failed: {', '.join(failed)}" if failed else "all the checks that ran passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
