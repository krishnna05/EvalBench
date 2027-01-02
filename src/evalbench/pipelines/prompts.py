"""Validate reviewed prompt inputs and optionally prepare local Parquet files."""

import argparse
import csv
import hashlib
import io
import json
import re
import tomllib
import unicodedata
from collections import Counter
from datetime import date
from itertools import product
from pathlib import Path
from tempfile import NamedTemporaryFile

FIELDS = ("prompt_id", "family_id", "split", "task", "prompt", "reference")
V1_TASKS = ("arithmetic", "extraction", "classification")
TASKS = (*V1_TASKS, "structured")
SPLITS = ("train", "validation", "test")
ID = re.compile(r"[a-z][a-z0-9_-]{0,63}")
MAX_BYTES = 2_000_000


def structured_answer(text: str) -> dict:
    """Accept a single flat object with unique keys and typed scalar values."""

    def unique(pairs):
        obj = dict(pairs)
        if not obj or len(obj) != len(pairs) or not all(obj):
            raise ValueError("Expected unique nonempty keys")
        return obj

    obj = json.loads(text, object_pairs_hook=unique)
    if not isinstance(obj, dict) or any(type(v) not in (str, int, bool) for v in obj.values()):
        raise ValueError("Expected a flat JSON object")
    return obj


def validate_rows(reader: csv.DictReader, version=1) -> list[dict[str, str]]:
    """Validate the registered task set without printing sensitive cell values."""
    tasks = {1: V1_TASKS, 2: TASKS}[version]
    if reader.fieldnames != list(FIELDS):
        raise ValueError("Unexpected CSV columns or column order")
    ids, texts = set(), set()
    families = {}
    rows = []
    for row in reader:
        line = reader.line_num
        if None in row or any(not value or value != value.strip() for value in row.values()):
            raise ValueError(f"Missing, extra or untrimmed field at line {line}")
        if not all(ID.fullmatch(row[key]) for key in ("prompt_id", "family_id")):
            raise ValueError(f"Invalid identifier at line {line}")
        task, split = row["task"], row["split"]
        if task not in tasks or split not in SPLITS:
            raise ValueError(f"Unknown task or split at line {line}")
        prompt, answer = row["prompt"], row["reference"]
        if len(prompt) > 2048 or len(answer) > 256 or not (prompt + answer).isprintable():
            raise ValueError(f"Invalid text at line {line}")
        if task == "arithmetic" and not re.fullmatch(r"-?[0-9]+", answer):
            raise ValueError(f"Expected an integer at line {line}")
        if task == "extraction" and answer not in prompt:
            raise ValueError(f"Missing extraction target at line {line}")
        if task == "structured":
            structured_answer(answer)
        normalized = " ".join(unicodedata.normalize("NFKC", prompt).casefold().split())
        if row["prompt_id"] in ids or normalized in texts:
            raise ValueError(f"Duplicate ID or prompt at line {line}")
        if families.setdefault(row["family_id"], (task, split)) != (task, split):
            raise ValueError(f"Family crosses tasks or splits at line {line}")
        ids.add(row["prompt_id"])
        texts.add(normalized)
        rows.append(row)
    if set(product(tasks, SPLITS)) - {(r["task"], r["split"]) for r in rows}:
        raise ValueError("Every task must cover all three splits")
    return rows


def load_prompts(root: Path, source: str) -> list[dict[str, str]]:
    """Accept only exact source bytes approved for offline use by the register."""
    registry = tomllib.loads((root / "configs/sources.toml").read_text(encoding="utf-8"))
    if not ID.fullmatch(source) or source not in registry["sources"]:
        raise ValueError("Unknown source")
    record = registry["sources"][source]
    if (
        type(record.get("schema_version")) is not int
        or record["schema_version"] not in (1, 2)
        or record.get("allow_offline") is not True
        or record.get("publish_text") is not False
        or record.get("publish_results") is not False
        or type(record.get("reviewed_on")) is not date
        or not all(
            isinstance(record.get(k), str) and record[k].strip() for k in ("origin", "license")
        )
    ):
        raise ValueError("Unsupported schema or incomplete source approval")
    with (root / "data/sample" / f"{source}.csv").open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or hashlib.sha256(raw).hexdigest() != record.get("sha256"):
        raise ValueError("Source exceeds size limit or differs from reviewed content")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8")), strict=True)
    rows = validate_rows(reader, record["schema_version"])
    if len(rows) != record.get("rows"):
        raise ValueError("Row count differs from register")
    return [{"source_id": source, **row} for row in rows]


def write_parquet(root: Path, source: str) -> Path:
    """Revalidate before writing and replace only after a successful read-back."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    rows = load_prompts(root, source)
    version = b"prompts-v2" if any(r["task"] == "structured" for r in rows) else b"prompts-v1"
    schema = pa.schema(
        [pa.field(name, pa.string(), nullable=False) for name in ("source_id", *FIELDS)],
        metadata={b"evalbench.schema": version, b"scope": b"offline"},
    )
    table = pa.Table.from_pylist(rows, schema=schema)
    target = root / "data/processed" / f"{source}.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        path = Path(temp.name)
    try:
        pq.write_table(table, path, compression="zstd")
        if not table.equals(pq.read_table(path), check_metadata=True):
            raise ValueError("Parquet round trip failed")
        path.replace(target)
    finally:
        path.unlink(missing_ok=True)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--source", default="pilot-v1")
    parser.add_argument("--prepare", action="store_true", help="Write local Parquet")
    args = parser.parse_args()
    try:
        if args.prepare:
            path = write_parquet(args.root, args.source)
            print(f"Prepared {path.name} ({path.stat().st_size} bytes)")
        else:
            rows = load_prompts(args.root, args.source)
            print(f"Validated {len(rows)} prompts", dict(Counter(r["split"] for r in rows)))
    except (OSError, KeyError, TypeError, ValueError, csv.Error) as exc:
        parser.error(f"Check source files and permissions. {exc}")


if __name__ == "__main__":
    main()
