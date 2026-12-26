"""Check the installed distribution from outside the source tree."""

import subprocess
import sys
import tomllib
from pathlib import Path

import inference_atlas


def test_distribution_version_matches_project():
    root = Path(__file__).resolve().parents[1]
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert inference_atlas.__version__ == config["project"]["version"]


def test_isolated_import(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", "-c", "import inference_atlas as ia; print(ia.__version__)"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.stdout.strip() == inference_atlas.__version__
