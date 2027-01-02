import hashlib
import json
from dataclasses import replace
from unittest.mock import Mock

import numpy as np
import pytest

from evalbench.pipelines import features, runner, train
from evalbench.pipelines.prompts import V1_TASKS
from evalbench.pipelines.providers import Result
from evalbench.pipelines.snapshot import stage


def test_request_only():
    prompt = dict(
        prompt="a b", task="arithmetic", family_id="family", prompt_id="a", reference="answer"
    )
    outcome = dict(status="success", output_tokens=3, elapsed_ms=7, input_tokens=99)
    a = features.example(prompt, outcome, "train")
    b = features.example(
        dict(prompt, reference="later"), dict(outcome, status="failed"), "train"
    )
    assert a.x == b.x == (3, 3, 2, 1, 0, 0, 0)
    assert a.failure == 0 and b.failure == 1 and b.elapsed_ms is b.output_tokens is None
    for status in ("pending", "unknown"):
        assert features.example(prompt, {"status": status}, "test").failure is None


def test_leakage():
    rows, _ = features.synthetic()
    first = rows[0]
    assert len({row.text_hash for row in rows}) == len(rows) == 420
    with pytest.raises(ValueError, match="leakage"):
        features.partition(
            [*rows, replace(first, prompt_id="alias", family="other", split="test")]
        )
    for change in (
        dict(split="validation"),
        dict(split="test", prompt_id="fresh"),
        dict(split="test", family="fresh"),
        dict(split="temporal"),
    ):
        with pytest.raises(ValueError):
            features.partition([*rows, replace(first, **change)])
    groups = features.partition([*rows, replace(rows[-1], split="temporal")])
    assert len(groups["temporal"]) == 1


def test_metrics_and_sparse_targets():
    assert train.metrics(np.array([1, 4]), [3, 5], False) == {"mae": 1.5}
    scored = train.metrics(np.array([0, 1]), [0.25, 0.75], True)
    assert scored["brier"] == 0.0625
    assert [b["observed"] for b in scored["calibration"]] == [0, 1]
    rows, _ = features.synthetic()
    groups = features.partition([replace(r, failure=0, output_tokens=None) for r in rows])
    for target in ("failure", "output_tokens"):
        assert train.experiment(groups, target, 42)["status"] == "insufficient"


def test_private_gate_and_temporal_run(tmp_path, monkeypatch):
    (tmp_path / "configs").mkdir()
    folder = tmp_path / "data/sample"
    folder.mkdir(parents=True)
    lines = ["prompt_id,family_id,split,task,prompt,reference"]
    for split in features.SPLITS:
        for task in V1_TASKS:
            key = f"{split}-{task}"
            answer = "1" if task == "arithmetic" else "word"
            lines.append(f"{key},{key},{split},{task},{key} word,{answer}")
    raw = ("\n".join(lines) + "\n").encode()
    (folder / "exercise.csv").write_bytes(raw)
    register = tmp_path / "configs/sources.toml"
    register.write_text(
        f"""[sources.exercise]
schema_version=1
license="Tests only"
origin="Generated"
reviewed_on=2025-01-01
rows=9
allow_offline=true
allow_training=true
publish_results=false
publish_text=false
sha256="{hashlib.sha256(raw).hexdigest()}"
""",
        encoding="utf8",
    )
    monkeypatch.setattr(runner, "generate", Mock(return_value=Result("word", 2, 1)))
    plan = runner.Plan("example", "rev", "cpu", "warm", source="exercise")
    for index, name in enumerate(("first", "later"), 1):
        monkeypatch.setattr(
            runner, "now", Mock(return_value=f"2025-01-0{index}T00:00:00+00:00")
        )
        runner.run(tmp_path, name, plan, execute=True)
    stage(tmp_path, "demo", ["first", "later"])
    rows, meta = features.private(tmp_path, "demo", "first", "later")
    assert meta["scope"] == "private"
    assert {k: len(v) for k, v in features.partition(rows).items()} == {
        "train": 3,
        "validation": 3,
        "test": 3,
        "temporal": 3,
    }
    with pytest.raises(ValueError, match="later"):
        features.private(tmp_path, "demo", "later", "first")
    register.write_text(
        register.read_text().replace("allow_training=true", "allow_training=false")
    )
    with pytest.raises(ValueError, match="approved"):
        features.private(tmp_path, "demo", "first", None)


def test_reproduce(tmp_path):
    pytest.importorskip("sklearn")
    pytest.importorskip("xgboost")
    path = train.run(tmp_path, "exercise", fixture=True)
    report = json.loads(path.read_bytes())
    assert not report["publish"] and report["source"]["scope"] == "synthetic"
    for item in report["targets"].values():
        assert len(item["validation"]) == 5
        assert item["selected"] == min(
            item["validation"], key=lambda k: item["validation"][k][item["loss"]]
        )
        assert item["test"]["baseline"] and item["test"]["selected"]
    assert train.run(tmp_path, "exercise", fixture=True, verify=True) == path
    with pytest.raises(ValueError, match="already exists"):
        train.run(tmp_path, "exercise", fixture=True)
    with pytest.raises(ValueError, match="differs"):
        train.run(tmp_path, "exercise", seed=7, fixture=True, verify=True)


def test_holdout_never_selects_candidate():
    pytest.importorskip("sklearn")
    pytest.importorskip("xgboost")
    rows, _ = features.synthetic()
    changed = [
        replace(r, elapsed_ms=9999) if r.split == "test" and r.elapsed_ms is not None else r
        for r in rows
    ]
    first, second = [
        train.experiment(features.partition(data), "elapsed_ms", 42) for data in (rows, changed)
    ]
    assert first["validation"] == second["validation"]
    assert first["selected"] == second["selected"]
    assert first["test"] != second["test"]
