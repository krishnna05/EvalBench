"""Bounded, read-only analytics over locally staged snapshot-v1 directories."""

import csv
import hashlib
import io
import json
from contextlib import contextmanager
from pathlib import Path

import duckdb
import pyarrow.parquet as pq

from evalbench import __version__
from evalbench.services.reports import METHOD

MAX_BYTES = 25 * 1024 * 1024
MAX_EXPORT = 1000
MAX_PAGE = 100
MAX_RUNS = 100
FILTERS = (
    "run_id",
    "provider",
    "model",
    "revision",
    "source",
    "task",
    "split",
    "family_id",
    "prompt_id",
    "status",
    "error",
)
SORT = ("run_id", "prompt_id", "task", "score", "elapsed_ms", "status", "output_tokens")
DETAIL = """run_id, provider, model, revision, source, id, prompt_id, family_id, task,
            split, repetition, status, error, score, input_tokens, output_tokens,
            elapsed_ms, attempts, timeouts"""
SUMMARY = """
    SELECT run_id, provider, model, revision, source,
        count(*) scheduled, count(DISTINCT prompt_id) prompts,
        count(*) FILTER (status='success') succeeded,
        count(*) FILTER (status='failed') failed,
        count(*) FILTER (status='pending') pending,
        count(*) FILTER (status='unknown') AS unknown_count,
        count(*) FILTER (issued) issued_count,
        sum(attempts) AS attempt_count, sum(timeouts) AS timeout_count,
        count(score) scored, avg(score) quality,
        count(score) / count(*) coverage,
        count(*) FILTER (status='success') / nullif(count(*) FILTER (issued),0) reliability,
        median(elapsed_ms) FILTER (status='success') median_ms,
        quantile_cont(elapsed_ms,0.95) FILTER (status='success') p95_ms
    FROM filtered GROUP BY run_id, provider, model, revision, source ORDER BY run_id
"""


def check(ok, message):
    if not ok:
        raise ValueError(message)


def load_tables(db, folder):
    manifest_path = folder / "manifest.json"
    check(manifest_path.stat().st_size <= 1024 * 1024, "Manifest too large")
    raw = manifest_path.read_bytes()
    manifest = json.loads(raw)
    check(
        manifest["schema"] == "snapshot-v1"
        and manifest["version"] == folder.name
        and manifest["scope"] in ("fixture", "private")
        and manifest["publish_text"] is False
        and manifest["publish_results"] is False,
        "Expected an offline snapshot-v1 manifest",
    )
    runs = manifest["runs"]
    check(0 < len(runs) <= MAX_RUNS, "Run limit exceeded")
    db.execute("""CREATE TEMP TABLE runs(run_id VARCHAR PRIMARY KEY, provider VARCHAR,
               model VARCHAR, revision VARCHAR, source VARCHAR)""")
    db.executemany(
        "INSERT INTO runs VALUES (?,?,?,?,?)",
        [
            (name, *(run["config"][key] for key in ("provider", "model", "revision", "source")))
            for name, run in runs.items()
        ],
    )
    remaining = MAX_BYTES
    for name in ("observations", "attempts"):
        path = folder / f"{name}.parquet"
        entry = manifest["files"][path.name]
        size = path.stat().st_size
        remaining -= size
        check(remaining >= 0 and size == entry["bytes"], "Unexpected snapshot size")
        with path.open("rb") as stream:
            check(
                hashlib.file_digest(stream, "sha256").hexdigest() == entry["sha256"],
                "Snapshot checksum mismatch",
            )
        with pq.ParquetFile(path) as file:
            metadata = file.schema_arrow.metadata or {}
            check(
                all(
                    metadata.get(key.encode()) == manifest[key].encode()
                    for key in ("schema", "scope", "version")
                ),
                "Snapshot metadata mismatch",
            )
            check(file.metadata.num_rows == entry["rows"] <= 1_000_000, "Invalid row count")
        check(not any(c in str(path) for c in "*?["), "Unsupported snapshot path")
        db.from_parquet(str(path), hive_partitioning=False).create_view(name)

    db.execute("""
        CREATE TEMP VIEW facts AS
        WITH requests AS (
            SELECT run_id,id,count(*) attempts,count(*) FILTER (outcome='timeout') timeouts,
                   bool_or(outcome!='interrupted') issued
            FROM attempts GROUP BY run_id,id
        )
        SELECT o.run_id,r.provider,r.model,r.revision,r.source,o.id,o.prompt_id,
               o.family_id,o.task,o.split,o.repetition,o.status,o.error,o.score,
               o.input_tokens,o.output_tokens,o.elapsed_ms,coalesce(a.attempts,0) attempts,
               coalesce(a.timeouts,0) timeouts,coalesce(a.issued,false) issued
        FROM observations o JOIN runs r USING(run_id)
        LEFT JOIN requests a USING(run_id,id)
    """)
    counts = dict(db.execute("SELECT run_id,count(*) FROM facts GROUP BY run_id").fetchall())
    check(
        counts == {key: sum(run["statuses"].values()) for key, run in runs.items()}
        and sum(counts.values()) == manifest["files"]["observations.parquet"]["rows"],
        "Run counts differ from manifest",
    )
    return dict(
        app_version=__version__,
        method=METHOD,
        version=folder.name,
        scope=manifest["scope"],
        scorer=manifest["scorer"],
        manifest_sha256=hashlib.sha256(raw).hexdigest(),
    )


@contextmanager
def open_snapshot(folder: Path):
    """Use only trusted, immutable local output from the staging pipeline."""
    with duckdb.connect(
        config={"threads": 1, "memory_limit": "128MB", "max_temp_directory_size": "0B"}
    ) as db:
        try:
            metadata = load_tables(db, folder.resolve())
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("Malformed snapshot manifest") from exc
        yield Analytics(db, metadata)


def csv_value(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


class Analytics:
    def __init__(self, db, metadata):
        self._db = db
        self.metadata = metadata

    def _query(self, sql, filters, params=()):
        filters = {} if filters is None else filters
        check(
            isinstance(filters, dict)
            and all(
                key in FILTERS and isinstance(value, str) and 0 < len(value) <= 256
                for key, value in filters.items()
            ),
            "Unsupported filter",
        )
        where = " AND ".join(f"{key} = ?" for key in filters) or "TRUE"
        cursor = self._db.execute(
            f"WITH filtered AS (SELECT * FROM facts WHERE {where}) " + sql,
            [*filters.values(), *params],
        )
        columns = [c[0] for c in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]

    def summary(self, filters=None):
        return self._query(SUMMARY, filters)

    def page(self, filters=None, *, limit=25, offset=0, sort="run_id", descending=False):
        check(
            type(limit) is int
            and 1 <= limit <= MAX_PAGE
            and type(offset) is int
            and 0 <= offset <= 1_000_000,
            "Invalid page bounds",
        )
        check(sort in SORT and type(descending) is bool, "Unsupported sort")
        direction = "DESC" if descending else "ASC"
        return self._query(
            f"""SELECT {DETAIL} FROM filtered
            ORDER BY {sort} {direction} NULLS LAST, run_id, id LIMIT ? OFFSET ?""",
            filters,
            (limit, offset),
        )

    def export_csv(self, filters=None, *, summary=False):
        """Reject oversized reports instead of silently returning partial results."""
        if summary:
            rows = self.summary(filters)
        else:
            rows = self._query(
                f"SELECT {DETAIL} FROM filtered ORDER BY run_id,id LIMIT ?",
                filters,
                (MAX_EXPORT + 1,),
            )
        check(rows, "No matching rows")
        check(len(rows) <= MAX_EXPORT, "Narrow filters before exporting")
        output = io.StringIO(newline="")
        writer = csv.writer(output, quoting=csv.QUOTE_ALL)
        writer.writerow([*self.metadata, "filters", *rows[0]])
        selection = json.dumps(filters or {}, sort_keys=True)
        for row in rows:
            writer.writerow(
                [csv_value(v) for v in (*self.metadata.values(), selection, *row.values())]
            )
        check(output.tell() <= 2_000_000, "Report too large")
        return output.getvalue()
