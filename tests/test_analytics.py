import csv
import io
import json
from pathlib import Path
from shutil import copyfile
from unittest.mock import Mock

import duckdb
import pytest

from evalbench.pipelines import runner
from evalbench.pipelines.providers import Result
from evalbench.pipelines.snapshot import stage
from evalbench.services import analytics
from evalbench.services.analytics import open_snapshot


@pytest.fixture
def root(tmp_path):
    for path in ("configs/sources.toml", "data/sample/pilot-v1.csv"):
        (tmp_path / path).parent.mkdir(parents=True)
        copyfile(Path(__file__).resolve().parents[1] / path, tmp_path / path)
    return tmp_path


@pytest.fixture
def folder(root):
    return stage(root, "demo", synthetic=True)


def test_hand_checked_fixture(folder):
    with open_snapshot(folder) as service:
        (row,) = service.summary()
        assert row["scheduled"] == row["prompts"] == 18
        assert row["scored"] == row["succeeded"] == 15
        assert row["failed"] == row["pending"] == row["unknown_count"] == 1
        assert row["attempt_count"] == 17 and row["issued_count"] == 16
        assert row["timeout_count"] == 1
        assert row["quality"] == pytest.approx(10 / 15)
        assert row["coverage"] == pytest.approx(15 / 18)
        assert row["reliability"] == pytest.approx(15 / 16)
        assert row["median_ms"] == row["p95_ms"] == 1
        (empty,) = service.summary({"task": "arithmetic", "split": "train"})
        assert empty["scheduled"] == 2 and empty["coverage"] == 0
        assert empty["quality"] is empty["median_ms"] is empty["reliability"] is None
        assert service.summary({"model": "no match"}) == []
    with pytest.raises(duckdb.ConnectionException):
        service.summary()


def test_page_and_csv(folder, monkeypatch):
    with open_snapshot(folder) as service:
        filters = {"provider": "ollama", "model": "fixture", "split": "test"}
        opts = dict(sort="score", descending=True)
        rows = service.page(filters, **opts)
        assert len(rows) == 6
        assert rows == [
            item
            for n in range(0, 6, 2)
            for item in service.page(filters, limit=2, offset=n, **opts)
        ]
        assert service.page(filters, offset=6) == []
        assert len({r["id"] for r in rows}) == 6
        report = list(csv.DictReader(io.StringIO(service.export_csv(filters))))
        assert len(report) == 6
        assert json.loads(report[0]["filters"]) == filters
        assert report[0]["scope"] == "fixture" and report[0]["version"] == "demo"
        assert len(report[0]["manifest_sha256"]) == 64
        assert not {"text", "response", "reference", "prompt"} & report[0].keys()
        (summary,) = csv.DictReader(io.StringIO(service.export_csv(filters, summary=True)))
        assert summary["scheduled"] == "6"
        monkeypatch.setattr(analytics, "MAX_EXPORT", 5)
        with pytest.raises(ValueError, match="Narrow"):
            service.export_csv(filters)
        with pytest.raises(ValueError, match="No matching"):
            service.export_csv({"run_id": "missing"})


def test_query_boundaries(folder):
    with open_snapshot(folder) as service:
        for options in (
            {"limit": 101},
            {"limit": True},
            {"offset": -1},
            {"sort": "id; DROP TABLE runs"},
            {"filters": {"model OR TRUE": "x"}},
            {"filters": {"task": ["x"]}},
        ):
            with pytest.raises(ValueError):
                service.page(**options)
        assert service.page({"model": "' OR TRUE --"}) == []
        assert len(service.page()) == 18


def test_corrupted_snapshot(folder):
    path = folder / "observations.parquet"
    data = path.read_bytes()
    path.write_bytes(b"xxxx" + data[4:])
    with pytest.raises(ValueError, match="checksum"), open_snapshot(folder):
        pass


def test_run_filters_and_retries(root, monkeypatch):
    plan = runner.Plan("=local", "v1", "cpu", "warm", quota=3)
    monkeypatch.setattr(
        runner, "time", Mock(monotonic=Mock(side_effect=[0, 5, 6, 7, 8, 11] * 2))
    )
    for name in ("first", "second"):
        monkeypatch.setattr(
            runner,
            "generate",
            Mock(
                side_effect=[
                    Result(error="timeout", retryable=True),
                    Result("75"),
                    Result("wrong"),
                ]
            ),
        )
        runner.run(root, name, plan, execute=True)
    folder = stage(root, "paired", ["second", "first"])
    with open_snapshot(folder) as service:
        rows = service.summary()
        assert [r["run_id"] for r in rows] == ["first", "second"]
        (item,) = service.summary({"run_id": "second"})
        assert item["attempt_count"] == 3 and item["timeout_count"] == 1
        assert item["issued_count"] == 2 and item["reliability"] == 1
        assert item["quality"] == 0.5 and item["median_ms"] == 2000
        assert item["p95_ms"] == pytest.approx(2900)
        report = service.export_csv({"run_id": "second", "status": "success"})
        assert next(csv.DictReader(io.StringIO(report)))["model"] == "'=local"
