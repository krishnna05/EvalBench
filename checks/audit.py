"""Read-only checks for a clean checkout. Never print matched credentials."""

import argparse
import re
import subprocess
from pathlib import Path

from evalbench.services import history, overview, prediction, pricing

PRIVATE = re.compile(
    r"(^|/)(\.env($|\.)|secrets\.toml$|\.venv[^/]*/|mlruns/|data/(raw|processed)/)"
    r"|\.(pem|key|sqlite3?|duckdb|pkl|joblib|log|parquet)$",
    re.I,
)
SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{36}"
    rb"|github_pat_[A-Za-z0-9_]{60,}|sk-(?:proj-)?[A-Za-z0-9_-]{32,}"
    rb"|AKIA[A-Z0-9]{16}|https?://[^/\s:@]+:[^/\s@]+@"
)


def git(*args):
    return subprocess.check_output(["git", *args])


def scan_history():
    if git("rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError("Fetch full history before auditing")
    seen = set()
    for rev in git("rev-list", "HEAD").decode().splitlines():
        for item in git("ls-tree", "-rz", rev).split(b"\0"):
            if not item:
                continue
            meta, path = item.split(b"\t", 1)
            mode, kind, sha = meta.split()
            if kind != b"blob" or mode == b"120000" or PRIVATE.search(path.decode()):
                raise ValueError(f"Review restricted path at {rev[:10]} ({sha.decode()})")
            seen.add(sha)
    with subprocess.Popen(
        ["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as proc:
        for sha in sorted(seen):
            proc.stdin.write(sha + b"\n")
            proc.stdin.flush()
            size = int(proc.stdout.readline().split()[-1])
            if size > 10 * 1024**2:
                proc.kill()
                raise ValueError(f"Review large object {sha.decode()}")
            if SECRET.search(proc.stdout.read(size + 1)):
                raise ValueError(f"Review possible credential in object {sha.decode()}")
        proc.stdin.close()
        if proc.wait():
            raise ValueError("Could not read Git objects")
    print(f"Checked {len(seen)} distinct blobs reachable from HEAD")


def validate_public():
    folder = Path("dashboard")
    files = {
        "overview.json": overview.APPROVED_SHA256,
        "history.json": history.APPROVED_SHA256,
        "predictor.json": prediction.APPROVED_SHA256,
    }
    expected = {"assets/mark.svg"} | {name for name, pin in files.items() if pin}
    actual = {f.relative_to(folder).as_posix() for f in folder.rglob("*") if f.is_file()}
    if actual != expected:
        raise ValueError("Dashboard files differ from the approved set")
    release = overview.load_release(folder / "overview.json")
    if not release and (history.APPROVED_SHA256 or prediction.APPROVED_SHA256):
        raise ValueError("Dependent artifacts require an overview")
    history.load_history(folder, release)
    prediction.load_bundle(folder / "predictor.json", release)
    catalog = pricing.load_catalog(Path("configs/pricing.toml"))
    print(f"Dashboard bytes {sum((folder / f).stat().st_size for f in actual)}")
    print(f"Pricing {catalog.version}, release {release.version if release else 'absent'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-only", action="store_true", help="Check a packaged dashboard")
    if not parser.parse_args().public_only:
        scan_history()
    validate_public()
