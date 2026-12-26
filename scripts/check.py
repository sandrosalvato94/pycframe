"""Run every check of the project, without modifying any file.

On the Windows development machine it is started inside WSL by scripts/check.sh.
WARNING: do not start it with Python for Windows from a tool that runs its commands
in a sandbox: Windows 10 can crash (see docs/workflow.md). From a normal terminal it
works, without the linter and the format check: Ruff is a native executable.

Every check runs even if another one fails.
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
    use_ruff = in_ci or os.name != "nt"
    checks = {**RUFF_CHECKS, **TESTS} if use_ruff else TESTS

    failed = []
    for name, arguments in checks.items():
        print(f"== {name}", flush=True)
        if subprocess.run([sys.executable, *arguments], check=False, cwd=ROOT).returncode != 0:
            failed.append(name)

    print("== summary")
    if not use_ruff:
        print(f"skipped on Windows: {', '.join(RUFF_CHECKS)}")
    print(f"failed: {', '.join(failed)}" if failed else "all the checks that ran passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
