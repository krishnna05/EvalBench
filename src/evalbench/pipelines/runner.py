"""Plan a private benchmark. Only --execute contacts a local inference server."""

import argparse
import csv
import hashlib
import json
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from evalbench.pipelines.prompts import ID, load_prompts
from evalbench.pipelines.providers import PORTS, generate


@dataclass(frozen=True)
class Plan:
    model: str
    revision: str
    hardware: str
    conditions: str
    provider: str = "ollama"
    source: str = "pilot-v1"
    repeats: int = 1
    retries: int = 1
    timeout: int = 30
    tokens: int = 64
    quota: int = 36

    def __post_init__(self):
        if self.provider not in PORTS or self.model.lower().endswith((":cloud", "-cloud")):
            raise ValueError("Use a local model and supported provider")
        for value in (self.model, self.revision, self.hardware, self.conditions):
            if not value.strip() or not value.isprintable() or len(value) > 256:
                raise ValueError("Supply short, printable model and environment details")
        for field, low, high in (
            ("repeats", 1, 10),
            ("retries", 0, 3),
            ("timeout", 1, 300),
            ("tokens", 1, 512),
            ("quota", 1, 1000),
        ):
            n = getattr(self, field)
            if type(n) is not int or not low <= n <= high:
                raise ValueError(f"{field} must be between {low} and {high}")


def now():
    return datetime.now(UTC).isoformat()


def run_config(plan, rows):
    return json.dumps(
        {
            **asdict(plan),
            "schema": "run-v1",
            "temperature": 0,
            "port": PORTS[plan.provider],
            "rows_sha256": hashlib.sha256(
                json.dumps(rows, sort_keys=True).encode()
            ).hexdigest(),
        },
        sort_keys=True,
    )


def initialize(db, plan, rows):
    # Hold the writer lock across commits, including while a request is in flight.
    db.execute("PRAGMA locking_mode=EXCLUSIVE")
    db.execute("BEGIN EXCLUSIVE")
    db.execute("CREATE TABLE IF NOT EXISTS manifest (created_utc TEXT, config TEXT)")
    config = run_config(plan, rows)
    previous = db.execute("SELECT config FROM manifest").fetchone()
    if previous:
        if previous[0] != config:
            raise ValueError("Run configuration or inputs changed. Choose a new run ID")
        # An interrupted call may have reached the server. Never silently replay it.
        db.execute("""UPDATE observations SET status='unknown', error='interrupted'
                      WHERE id IN (SELECT id FROM attempts WHERE outcome='reserved')""")
        db.execute("UPDATE attempts SET outcome='interrupted' WHERE outcome='reserved'")
    else:
        db.execute("INSERT INTO manifest VALUES (?,?)", (now(), config))
        db.execute("""CREATE TABLE observations (
            id TEXT PRIMARY KEY, prompt_id TEXT, task TEXT, split TEXT, repetition INTEGER,
            status TEXT DEFAULT 'pending', error TEXT, input_tokens INTEGER,
            output_tokens INTEGER, elapsed_ms REAL, scorer_version TEXT, score REAL)""")
        db.execute("""CREATE TABLE attempts (
            id TEXT, number INTEGER, started_utc TEXT, outcome TEXT, elapsed_ms REAL,
            PRIMARY KEY(id, number))""")
        db.execute("CREATE TABLE responses (id TEXT PRIMARY KEY, text TEXT)")
        db.executemany(
            """INSERT INTO observations (id,prompt_id,task,split,repetition)
                          VALUES (?,?,?,?,?)""",
            (
                (f"{row['prompt_id']}/{rep}", row["prompt_id"], row["task"], row["split"], rep)
                for rep in range(1, plan.repeats + 1)
                for row in rows
            ),
        )
    db.commit()


def collect(db, plan, rows):
    initialize(db, plan, rows)
    prompts = {row["prompt_id"]: row["prompt"] for row in rows}
    used = db.execute("SELECT count(*) FROM attempts").fetchone()[0]
    pending = db.execute("""SELECT id,prompt_id FROM observations
                            WHERE status='pending' ORDER BY rowid""").fetchall()
    for key, prompt_id in pending:
        count = db.execute("SELECT count(*) FROM attempts WHERE id=?", (key,)).fetchone()[0]
        for number in range(count + 1, plan.retries + 2):
            if used >= plan.quota:
                return
            if number > 1:
                time.sleep(2 ** (number - 2))
            with db:
                db.execute(
                    "INSERT INTO attempts VALUES (?,?,?,'reserved',NULL)", (key, number, now())
                )
            used += 1
            start = time.monotonic()
            result = generate(plan, prompts[prompt_id])
            elapsed = (time.monotonic() - start) * 1000
            retry = result.retryable and number <= plan.retries
            with db:
                db.execute(
                    "UPDATE attempts SET outcome=?, elapsed_ms=? WHERE id=? AND number=?",
                    (result.error or "success", elapsed, key, number),
                )
                if not retry:
                    db.execute(
                        """UPDATE observations SET status=?, error=?, input_tokens=?,
                                  output_tokens=?, elapsed_ms=? WHERE id=?""",
                        (
                            "failed" if result.error else "success",
                            result.error,
                            result.input_tokens,
                            result.output_tokens,
                            elapsed,
                            key,
                        ),
                    )
                    if result.text is not None:
                        db.execute("INSERT INTO responses VALUES (?,?)", (key, result.text))
                    break


def run(root, run_id, plan, *, execute=False):
    if not ID.fullmatch(run_id):
        raise ValueError("Use a lowercase run ID starting with a letter")
    rows = load_prompts(root, plan.source)
    if not execute:
        return {"planned": len(rows) * plan.repeats, "attempt_limit": plan.quota}
    folder = root / "data/raw/runs"
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / f"{run_id}.sqlite3", timeout=0)) as db:
        collect(db, plan, rows)
        return dict(db.execute("SELECT status,count(*) FROM observations GROUP BY status"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--execute", action="store_true", help="Use an approved offline server")
    for name in ("model", "revision", "hardware", "conditions"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--provider", choices=PORTS, default=Plan.provider)
    parser.add_argument("--source", default=Plan.source)
    for name in ("repeats", "retries", "timeout", "tokens", "quota"):
        parser.add_argument(f"--{name}", type=int, default=getattr(Plan, name))
    args = vars(parser.parse_args())
    root, run_id, execute = args.pop("root"), args.pop("run_id"), args.pop("execute")
    try:
        summary = run(root, run_id, Plan(**args), execute=execute)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, csv.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(summary))
    if any(summary.get(state) for state in ("pending", "unknown", "failed")):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
