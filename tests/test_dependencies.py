import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
audit = runpy.run_path(str(ROOT / "checks/dependencies.py"))


def test_platform_pins():
    packages = audit["pins"]((ROOT / "constraints.txt").read_text("utf-8").splitlines())
    assert {"xgboost", "xgboost-cpu", "pillow"} <= packages.keys()


@pytest.mark.parametrize("lines", [[], ["a>=1"], ["a==1", "a==2"], ["-r untrusted.txt"]])
def test_reject_invalid_pins(lines):
    with pytest.raises(ValueError):
        audit["pins"](lines)


def test_advisory_policy(capsys):
    packages = {"pillow": "13.0.0"}
    issue = dict(id="CVE-2026-137940", fix_versions=[])
    row = dict(name="pillow", version="13.0.0", vulns=[issue])
    report = {"dependencies": [row]}
    verify = audit["verify"]
    verify(packages, report, release=False)
    assert "::warning::" in capsys.readouterr().out
    with pytest.raises(ValueError):
        verify(packages, report, release=True)
    for change in ({"fix_versions": ["13.0.1"]}, {"id": "another-advisory"}):
        row["vulns"] = [dict(issue, **change)]
        with pytest.raises(ValueError):
            verify(packages, report, release=False)
    row["vulns"] = []
    verify(packages, report, release=True)
    with pytest.raises(ValueError):
        verify(packages, {"dependencies": []}, release=False)
