"""Stage or reproduce a private snapshot from saved runs or an isolated fixture."""

import argparse
import csv
import hashlib
import json
import sqlite3
import tomllib
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

from evalbench.pipelines.evaluation import SCORER, SCORER_V2, evaluate, require
from evalbench.pipelines.prompts import ID, load_prompts
from evalbench.pipelines.runner import Plan, initialize

TEXT = pa.string()
INT = pa.int64()
BASE = [("run_id", TEXT), ("id", TEXT)]
SCHEMAS = {
    "observations": pa.schema(
        BASE
        + [
            ("prompt_id", TEXT),
            ("family_id", TEXT),
            ("task", TEXT),
            ("split", TEXT),
            ("repetition", INT),
            ("status", TEXT),
            ("error", TEXT),
            ("input_tokens", INT),
            ("output_tokens", INT),
            ("elapsed_ms", pa.float64()),
            ("scorer_version", TEXT),
            ("score", pa.int8()),
        ]
    ),
    "attempts": pa.schema(
        BASE
        + [
            ("number", INT),
            ("started_utc", TEXT),
            ("outcome", TEXT),
            ("elapsed_ms", pa.float64()),
        ]
    ),
}


def fixture(root, db):
    """Synthetic protocol examples only. Never write to the raw runs directory."""
    rows = load_prompts(root, "pilot-v1")
    initialize(db, Plan("fixture", "v1", "synthetic", "offline fixture", retries=0), rows)
    stamp = "2000-01-01T00:00:00+00:00"
    db.execute("UPDATE manifest SET created_utc=?", (stamp,))
    for index, prompt in enumerate(rows):
        key = prompt["prompt_id"] + "/1"
        if index == 0:
            continue
        status, error, elapsed = "success", None, 1.0
        if index == 1:
            status, error, elapsed = "unknown", "interrupted", None
        elif index == 2:
            status, error = "failed", "timeout"
        else:
            answer = "wrong" if index % 3 == 0 else prompt["reference"]
            db.execute("INSERT INTO responses VALUES (?,?)", (key, answer))
        db.execute(
            "INSERT INTO attempts VALUES (?,1,?,?,?)", (key, stamp, error or status, elapsed)
        )
        db.execute(
            "UPDATE observations SET status=?,error=?,elapsed_ms=? WHERE id=?",
            (status, error, elapsed, key),
        )


@contextmanager
def open_run(root, name, synthetic):
    path = root / "data/raw/runs" / f"{name}.sqlite3"
    uri = ":memory:" if synthetic else path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        if synthetic:
            fixture(root, db)
        else:
            db.execute("BEGIN")
        yield db


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(root, folder, version, runs, synthetic):
    scope = "fixture" if synthetic else "private"
    manifest = dict(
        schema="snapshot-v1",
        version=version,
        scope=scope,
        scorer=SCORER,
        publish_results=False,
        publish_text=False,
        price_version=None,
        pyarrow=pa.__version__,
        sources={},
        runs={},
        files={},
    )
    registry = tomllib.loads((root / "configs/sources.toml").read_text(encoding="utf-8"))
    tables = {name: [] for name in SCHEMAS}
    for name in sorted(runs):
        with open_run(root, name, synthetic) as db:
            meta, observations, attempts = evaluate(root, db)
        source = meta["config"]["source"]
        manifest["sources"][source] = registry["sources"][source]
        if registry["sources"][source]["schema_version"] == 2:
            manifest["scorer"] = SCORER_V2
        require(
            len({s["schema_version"] for s in manifest["sources"].values()}) == 1,
            "Use separate snapshots for different scoring versions",
        )
        manifest["runs"][name] = meta
        for table, rows in (("observations", observations), ("attempts", attempts)):
            tables[table].extend(dict(run_id=name, **row) for row in rows)

    for name, schema in SCHEMAS.items():
        path = folder / f"{name}.parquet"
        schema = schema.with_metadata(
            {"scope": scope, "schema": "snapshot-v1", "version": version}
        )
        table = pa.Table.from_pylist(tables[name], schema=schema)
        pq.write_table(table, path, compression="zstd")
        require(
            table.equals(pq.ParquetFile(path).read(), check_metadata=True),
            "Parquet round trip failed",
        )
        manifest["files"][path.name] = dict(
            rows=len(table), bytes=path.stat().st_size, sha256=digest(path)
        )
    (folder / "manifest.json").write_bytes(
        (json.dumps(manifest, sort_keys=True, indent=2, default=str) + "\n").encode()
    )


def stage(root, version, runs=(), *, synthetic=False, verify=False):
    require(bool(runs) != synthetic, "Choose saved runs or the isolated fixture")
    runs = ["fixture"] if synthetic else runs
    require(all(ID.fullmatch(name) for name in (version, *runs)), "Invalid identifier")
    require(len(set(runs)) == len(runs), "Duplicate run ID")
    target = root / "data/processed/snapshots" / version
    if verify:
        require(target.is_dir(), "Missing snapshot")
    else:
        require(not target.exists(), "Snapshot already exists. Use --verify or a new version")
        target.parent.mkdir(parents=True, exist_ok=True)
    # Keep scratch paths short on Windows while staying on the target volume.
    with TemporaryDirectory(dir=target.parent.parent) as temp:
        folder = Path(temp) / "stage"
        folder.mkdir()
        build(root, folder, version, runs, synthetic)
        if verify:
            require(
                {p.name for p in folder.iterdir()} == {p.name for p in target.iterdir()}
                and all(digest(p) == digest(target / p.name) for p in folder.iterdir()),
                "Snapshot does not match reproduction",
            )
        else:
            folder.rename(target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--version", required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run", action="append", default=[])
    group.add_argument("--fixture", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    try:
        path = stage(
            args.root, args.version, args.run, synthetic=args.fixture, verify=args.verify
        )
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, csv.Error) as exc:
        parser.error(str(exc))
    print("Verified" if args.verify else "Staged", path.name, "(offline only)")


if __name__ == "__main__":
    main()
