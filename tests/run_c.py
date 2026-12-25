"""Compiles and runs C programs for the tests.

New executables are never started on a Windows development machine (see
docs/workflow.md): there the program is built and run inside WSL. In CI it is run
directly, and a missing compiler is a failure, so that these tests are never skipped.
"""

import functools
import os
import shutil
import subprocess
from pathlib import Path

import pytest

IN_CI = os.environ.get("CI") == "true"
USE_WSL = os.name == "nt" and not IN_CI
FLAGS = ["-std=c99", "-Wall", "-Wextra", "-Wpedantic", "-Wconversion", "-Werror"]

# The program is built in a temporary folder of Linux, which is then deleted.
WSL_SCRIPT = """\
folder=$(mktemp -d) || exit 1
trap 'rm -r "$folder"' EXIT
gcc "$@" -o "$folder/program" && "$folder/program"
"""


def _run(command: list[str], folder: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        check=False,
        cwd=folder,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


@functools.cache
def _missing_tool() -> str | None:
    if not USE_WSL:
        return None if shutil.which("gcc") or shutil.which("clang") else "no gcc or clang"
    if not shutil.which("wsl"):
        return "no WSL"
    return None if _run(["wsl", "-e", "gcc", "--version"]).returncode == 0 else "no gcc in WSL"


def run_c(folder: Path) -> str:
    """Build all the C files of the folder in one program, run it and return its output."""
    missing = _missing_tool()
    if missing and IN_CI:
        pytest.fail(f"cannot run the generated C: {missing}")
    if missing:
        pytest.skip(f"cannot run the generated C: {missing}")

    sources = sorted(path.name for path in folder.glob("*.c"))
    if USE_WSL:
        (folder / "run.sh").write_text(WSL_SCRIPT, encoding="utf-8", newline="\n")
        sanitizers = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        command = ["wsl", "-e", "bash", "run.sh", *FLAGS, *sanitizers, *sources]
        result = _run(command, folder)
    else:
        compiler = shutil.which("gcc") or shutil.which("clang")
        program = folder / "program.exe"
        result = _run([compiler, *FLAGS, *sources, "-o", str(program)], folder)
        if result.returncode == 0:
            result = _run([str(program)], folder)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout
