"""Check the installed distribution from outside the source tree."""

import subprocess
import sys
import tomllib
from pathlib import Path

import evalbench


def test_distribution_version_matches_project():
    root = Path(__file__).resolve().parents[1]
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert evalbench.__version__ == config["project"]["version"]


def test_isolated_import(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", "-c", "import evalbench; print(evalbench.__version__)"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.stdout.strip() == evalbench.__version__
