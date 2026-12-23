import tomllib
from pathlib import Path

import pycframe

PYPROJECT = Path(__file__).parents[1] / "pyproject.toml"


def test_version_matches_pyproject():
    # Fails also when the package was not reinstalled after a version change.
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    assert pycframe.__version__ == project["version"]
