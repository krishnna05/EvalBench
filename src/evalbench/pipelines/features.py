"""Request-time features for a single fixed model and inference configuration."""

import hashlib
import json
import random
import tomllib
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from evalbench.pipelines.prompts import ID, SPLITS, TASKS, load_prompts
from evalbench.pipelines.snapshot import digest, stage
from evalbench.services.prediction import FEATURES as FEATURES
from evalbench.services.prediction import TARGETS as TARGETS


@dataclass(frozen=True)
class Example:
    prompt_id: str
    family: str
    split: str
    text_hash: str
    x: tuple[int, ...]
    elapsed_ms: float | None
    output_tokens: int | None
    failure: int | None


def example(prompt, row, split):
    text = prompt["prompt"]
    task = prompt["task"]
    if task not in TASKS:
        raise ValueError("Unsupported task")
    x = (len(text), len(text.encode()), len(text.split()), *(int(task == t) for t in TASKS))
    status = row["status"]
    if status not in {"success", "failed", "pending", "unknown"}:
        raise ValueError("Unknown outcome")
    success = status == "success"
    normalized = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    return Example(
        prompt["prompt_id"],
        prompt["family_id"],
        split,
        hashlib.sha256(normalized.encode()).hexdigest(),
        x,
        row["elapsed_ms"] if success else None,
        row["output_tokens"] if success else None,
        int(not success) if status in {"success", "failed"} else None,
    )


def partition(rows):
    groups = {name: [] for name in (*SPLITS, "temporal")}
    families = {}
    prompts = {}
    texts = {}
    for row in rows:
        # The optional later run remeasures only the untouched test families.
        original = "test" if row.split == "temporal" else row.split
        if (
            original not in SPLITS
            or families.setdefault(row.family, original) != original
            or texts.setdefault(row.text_hash, row.prompt_id) != row.prompt_id
            or prompts.setdefault(row.prompt_id, (row.family, row.text_hash, row.x))
            != (row.family, row.text_hash, row.x)
        ):
            raise ValueError("Prompt or family leakage across partitions")
        groups[row.split].append(row)
    if not all(groups[name] for name in SPLITS):
        raise ValueError("Missing required partition")
    test_ids = {r.prompt_id for r in groups["test"]}
    if any(r.prompt_id not in test_ids for r in groups["temporal"]):
        raise ValueError("Unexpected temporal prompt")
    return {key: group for key, group in groups.items() if group}


def synthetic():
    """Deterministic development exercise independent of all registered sources."""
    rng = random.Random(731)
    rows = []
    for split, n in zip(SPLITS, (240, 90, 90), strict=True):
        for i in range(n):
            task = TASKS[(i // 3) % len(TASKS)]
            prompt = dict(
                prompt_id=f"{split}-{i}",
                family_id=f"{split}-family-{i // 3}",
                task=task,
                prompt="word " * rng.randint(3, 90) + f"{len(rows):03d}",
            )
            length = len(prompt["prompt"])
            failure = rng.random() < (0.55 if length > 300 else 0.08)
            row = dict(
                status="failed" if failure else "success",
                elapsed_ms=30 + length * 0.6 + rng.randrange(25),
                output_tokens=3 + length // 12 + rng.randrange(6),
            )
            rows.append(example(prompt, row, split))
    return rows, {"scope": "synthetic", "generator": "exercise-v3", "seed": 731}


def private(root: Path, version: str, run: str, later: str | None):
    """Reproduce the snapshot from its raw runs before opening the training inputs."""
    import pyarrow.parquet as pq

    if not ID.fullmatch(version) or not ID.fullmatch(run) or later == run:
        raise ValueError("Invalid snapshot or run selection")
    folder = root / "data/processed/snapshots" / version
    path = folder / "manifest.json"
    meta = json.loads(path.read_bytes())
    runs = meta["runs"]
    if (
        meta["scope"] != "private"
        or run not in runs
        or (later and later not in runs)
        or not 1 <= len(runs) <= 100
    ):
        raise ValueError("Select an existing private run")
    config = runs[run]["config"]
    source = config["source"]
    register = tomllib.loads((root / "configs/sources.toml").read_text(encoding="utf8"))
    if source == "pilot-v1" or register["sources"][source].get("allow_training") is not True:
        raise ValueError("Source is not approved for training")
    if later and (
        runs[later]["config"] != config
        or datetime.fromisoformat(runs[later]["created_utc"])
        <= datetime.fromisoformat(runs[run]["created_utc"])
    ):
        raise ValueError("Temporal run must be later with the same configuration")
    stage(root, version, list(runs), verify=True)
    prompts = {p["prompt_id"]: p for p in load_prompts(root, source)}
    rows = []
    table = pq.ParquetFile(folder / "observations.parquet")
    for batch in table.iter_batches(
        batch_size=1024,
        columns=["run_id", "prompt_id", "split", "status", "elapsed_ms", "output_tokens"],
    ):
        for row in batch.to_pylist():
            if row["run_id"] == run:
                split = row["split"]
            elif later and row["run_id"] == later and row["split"] == "test":
                split = "temporal"
            else:
                continue
            rows.append(example(prompts[row["prompt_id"]], row, split))
    return rows, dict(
        scope="private",
        version=version,
        run=run,
        later=later,
        source=source,
        manifest_sha256=digest(path),
        config_sha256=hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest(),
    )
