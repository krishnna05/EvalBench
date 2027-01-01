"""Audit every platform's pins without installing or executing project dependencies."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def pins(lines):
    packages = {}
    for line in lines:
        spec = line.partition(";")[0].strip()
        if not spec or spec.startswith("#"):
            continue
        if not re.fullmatch(r"[a-z0-9-]+==[a-zA-Z0-9.+-]+", spec):
            raise ValueError("Expected an exact public package pin")
        name, version = spec.split("==")
        if name in packages:
            raise ValueError("Duplicate package pin")
        packages[name] = version
    if not packages:
        raise ValueError("No packages to audit")
    return packages


def verify(packages, report, *, release):
    rows = report["dependencies"]
    found = {row["name"]: row["version"] for row in rows}
    if found != packages or len(rows) != len(packages):
        raise ValueError("Audit does not cover all pinned versions")
    blocked = False
    for row in rows:
        for issue in row["vulns"]:
            # The dashboard uses a fixed SVG and does not evaluate ImageMath expressions.
            pending = (
                not release
                and row["name"] == "pillow"
                and row["version"] == "13.0.0"
                and issue["id"] == "CVE-2026-137940"
                and issue["fix_versions"] == []
            )
            level = "warning" if pending else "error"
            print(f"::{level}::{row['name']} {row['version']} {issue['id']}")
            blocked |= not pending
    if blocked:
        raise ValueError("Resolve dependency advisories before proceeding")
    print(f"Checked {len(rows)} pinned dependencies")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", action="store_true", help="Block every known advisory")
    args = parser.parse_args()
    packages = pins(Path("constraints.txt").read_text(encoding="utf-8").splitlines())
    with TemporaryDirectory() as directory:
        requirements = Path(directory) / "pins.txt"
        requirements.write_text(
            "".join(f"{name}=={v}\n" for name, v in packages.items()), encoding="ascii"
        )
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pip_audit",
                "--strict",
                "--no-deps",
                "--disable-pip",
                "--progress-spinner",
                "off",
                "-r",
                str(requirements),
                "-f",
                "json",
            ],
            capture_output=True,
            text=True,
            timeout=240,
            check=False,
        )
        if result.returncode not in (0, 1) or not result.stdout.strip():
            raise RuntimeError(f"Dependency audit failed: {result.stderr}")
        report = json.loads(result.stdout)
        if result.returncode and not any(row["vulns"] for row in report["dependencies"]):
            raise RuntimeError("Audit exited unsuccessfully without reporting findings")
        verify(packages, report, release=args.release)


if __name__ == "__main__":
    main()
