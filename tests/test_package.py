from importlib.metadata import version

import pycframe


def test_installed_version_matches_package():
    assert pycframe.__version__ == "0.1.0"
    assert version("pycframe") == pycframe.__version__
