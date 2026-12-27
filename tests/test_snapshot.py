import json
import sqlite3
from contextlib import closing
from pathlib import Path
from shutil import copyfile
from unittest.mock import Mock

import pyarrow.parquet as pq
import pytest

from evalbench.pipelines import runner
from evalbench.pipelines.evaluation import score
from evalbench.pipelines.providers import Result
from evalbench.pipelines.snapshot import stage


@pytest.fixture
def root(tmp_path):
    for path in ("configs/sources.toml", "data/sample/pilot-v1.csv"):
        (tmp_path / path).parent.mkdir(parents=True)
        copyfile(Path(__file__).resolve().parents[1] / path, tmp_path / path)
    return tmp_path


@pytest.mark.parametrize(
    ("task", "reference", "answer", "expected"),
    [
        ("arithmetic", "75", " +0075\n", 1),
        ("arithmetic", "75", "75.0", 0),
        ("arithmetic", "75", "Answer: 75", 0),
        ("arithmetic", "75", "-75", 0),
        ("extraction", "B07", " B07 ", 1),
        ("extraction", "B07", "b07", 0),
        ("extraction", "Pine", "Pine.", 0),
        ("classification", "hold", "HOLD\n", 1),
        ("classification", "hold", "reorder or hold", 0),
        ("classification", "bug", "feature", 0),
    ],
)
def test_scores(task, reference, answer, expected):
    assert score(task, reference, answer) == expected


def test_synthetic(root):
    folder = stage(root, "v1", synthetic=True)
    assert not (root / "data/raw").exists()
    manifest = json.loads((folder / "manifest.json").read_bytes())
    assert manifest["scope"] == "fixture"
    assert not manifest["publish_results"] and not manifest["publish_text"]
    assert manifest["files"]["attempts.parquet"]["rows"] == 17
    table = pq.read_table(folder / "observations.parquet")
    assert table.schema.metadata[b"scope"] == b"fixture"
    assert not {"prompt", "reference", "text", "response"} & set(table.column_names)
    assert len(table) == 18
    assert table["score"].null_count == 3
    assert {r["status"] for r in table.to_pylist() if r["score"] is None} == {
        "failed",
        "pending",
        "unknown",
    }
    stage(root, "v1", synthetic=True, verify=True)
    with pytest.raises(ValueError, match="already exists"):
        stage(root, "v1", synthetic=True)
    for path in folder.iterdir():
        original = path.read_bytes()
        path.write_bytes(original + b"tampered")
        with pytest.raises(ValueError, match="reproduction"):
            stage(root, "v1", synthetic=True, verify=True)
        path.write_bytes(original)


@pytest.fixture
def saved(root, monkeypatch):
    plan = runner.Plan("local", "rev", "cpu", "warm", quota=3)
    monkeypatch.setattr(runner, "time", Mock(monotonic=lambda: 0))
    monkeypatch.setattr(
        runner,
        "generate",
        Mock(
            side_effect=[
                Result(error="timeout", retryable=True),
                Result("75", 10, 1),
                Result("private output"),
            ]
        ),
    )
    runner.run(root, "one", plan, execute=True)
    return root / "data/raw/runs/one.sqlite3"


def test_private_round_trip(root, saved):
    before = saved.read_bytes()
    copyfile(saved, saved.with_name("two.sqlite3"))
    folder = stage(root, "v2", ["two", "one"])
    stage(root, "v2", ["one", "two"], verify=True)
    assert saved.read_bytes() == before
    observations = pq.read_table(folder / "observations.parquet").to_pylist()
    assert len({(r["run_id"], r["id"]) for r in observations}) == 36
    assert [r["score"] for r in observations if r["status"] == "success"] == [1, 0, 1, 0]
    assert len(pq.read_table(folder / "attempts.parquet")) == 6
    assert all(b"private output" not in p.read_bytes() for p in folder.iterdir())


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM responses",
        "DELETE FROM observations WHERE id='ar-001/1'",
        "UPDATE observations SET split='test'",
        "UPDATE observations SET output_tokens=99 WHERE status='success'",
        "UPDATE attempts SET elapsed_ms=1e999",
        "UPDATE attempts SET number=5 WHERE number=2",
        "UPDATE attempts SET outcome='reserved'",
        "UPDATE manifest SET config=replace(config,'run-v1','run-v2')",
        "INSERT INTO responses VALUES ('ar-003/1','unpaired')",
    ],
)
def test_invalid_run(root, saved, sql):
    with closing(sqlite3.connect(saved)) as db:
        db.execute(sql)
        db.commit()
    with pytest.raises(ValueError):
        stage(root, "bad", ["one"])
    assert not (root / "data/processed/snapshots/bad").exists()


def test_identifiers(root):
    for version, runs in [
        ("../escape", ["one"]),
        ("v1", ["../escape"]),
        ("v1", ["one", "one"]),
    ]:
        with pytest.raises(ValueError):
            stage(root, version, runs)
    assert not (root / "data/processed").exists()
