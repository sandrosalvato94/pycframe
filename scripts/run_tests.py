"""Reinstall the package and run the tests against the installed copy.

Every argument is passed on to pytest, for example:

    .venv\\Scripts\\python scripts\\run_tests.py -k enum
"""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    # setuptools reuses build/: modules removed from src/ would be installed again.
    build = ROOT / "build"
    if build.exists():
        shutil.rmtree(build)

    # "python -m" avoids the executables in the scripts folder of the environment.
    for arguments in (["pip", "install", "--quiet", "."], ["pytest", *sys.argv[1:]]):
        result = subprocess.run([sys.executable, "-m", *arguments], check=False, cwd=ROOT)
        if result.returncode != 0:
            return result.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
