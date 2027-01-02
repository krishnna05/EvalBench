import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from shutil import copyfile

import pyarrow.parquet as pq
import pytest

from evalbench.pipelines import benchmark, features, runner, snapshot
from evalbench.pipelines.evaluation import SCORER_V2, score
from evalbench.pipelines.prompts import TASKS, load_prompts, structured_answer, write_parquet
from evalbench.pipelines.providers import Result
from evalbench.services.publication import approval

ROOT = Path(__file__).resolve().parents[1]
SOURCE = benchmark.SOURCE
CSV = Path("data/sample/benchmark-v2.csv")


@pytest.fixture
def workspace(tmp_path):
    for path in (CSV, Path("configs/sources.toml"), Path("data/sample/pilot-v1.csv")):
        (tmp_path / path.parent).mkdir(parents=True, exist_ok=True)
        copyfile(ROOT / path, tmp_path / path)
    return tmp_path


def test_reproducible_split_and_labels(workspace):
    assert benchmark.generate() == (workspace / CSV).read_bytes()
    rows = load_prompts(workspace, SOURCE)
    assert len(rows) == 400
    assert len({r["family_id"] for r in rows}) == 40
    for task in TASKS:
        subset = [r for r in rows if r["task"] == task]
        assert Counter(r["split"] for r in subset) == {
            "train": 60,
            "validation": 20,
            "test": 20,
        }
    families = defaultdict(list)
    for row in rows:
        families[row["family_id"]].append(row)
        assert score(row["task"], row["reference"], row["reference"]) == 1
    for family, group in families.items():
        assert len(group) == 10 and len({r["split"] for r in group}) == 1
        labels = Counter(r["reference"] for r in group)
        assert len(labels) > 1
        if family.startswith("classification"):
            assert labels == {"yes": 5, "no": 5}
    for row in families["arithmetic-08"]:
        length, daily, days = map(int, re.findall(r"\d+", row["prompt"]))
        assert int(row["reference"]) == length - daily * days >= 0
    for row in families["arithmetic-07"]:
        size, total = map(int, re.findall(r"\d+", row["prompt"]))
        assert int(row["reference"]) == divmod(total, size)[1]
    table = pq.read_table(write_parquet(workspace, SOURCE))
    assert table.schema.metadata[b"evalbench.schema"] == b"prompts-v2"
    assert table.to_pylist() == rows
    with pytest.raises(ValueError, match="Unapproved"):
        approval(SOURCE)


@pytest.mark.parametrize(
    "answer",
    [
        '{"n":1,"on":1}',
        '{"n":true,"on":true}',
        '{"n":1.0,"on":true}',
        '{"n":1,"n":1,"on":true}',
        '{"n":1,"on":true,"extra":0}',
        '{"n":1}',
        'Answer: {"n":1,"on":true}',
        '["n",1]',
        '{"n":NaN,"on":true}',
        '{"n":{"value":1},"on":true}',
    ],
)
def test_json_scoring(answer):
    reference = '{"n":1,"on":true}'
    assert score("structured", reference, answer) == 0
    assert score("structured", reference, ' { "on": true, "n": 1 }\n') == 1


@pytest.mark.parametrize("invalid", ["{}", '{"x":null}', '{"x":[]}', '{"x":1,"x":2}'])
def test_invalid_json_reference(invalid):
    with pytest.raises(ValueError):
        structured_answer(invalid)


def test_offline_pipeline(workspace, monkeypatch):
    rows = load_prompts(workspace, SOURCE)
    answers = {row["prompt"]: row["reference"] for row in rows}
    plan = runner.Plan("mock", "v1", "cpu", "test only", source=SOURCE, retries=0, quota=400)
    assert runner.run(workspace, "check", plan) == {"planned": 400, "attempt_limit": 400}
    assert not (workspace / "data/raw").exists()
    monkeypatch.setattr(runner, "generate", lambda plan, text: Result(answers[text], 20, 10))
    assert runner.run(workspace, "check", plan, execute=True) == {"success": 400}
    folder = snapshot.stage(workspace, "check", ["check"])
    meta = json.loads((folder / "manifest.json").read_bytes())
    assert meta["scorer"] == SCORER_V2
    assert not meta["publish_results"] and not meta["publish_text"]
    observations = pq.read_table(folder / "observations.parquet").to_pylist()
    assert len(observations) == 400
    assert all(r["score"] == 1 and r["scorer_version"] == SCORER_V2 for r in observations)
    samples, _ = features.private(workspace, "check", "check", None)
    groups = features.partition(samples)
    assert {k: len(v) for k, v in groups.items()} == {
        "train": 240,
        "validation": 80,
        "test": 80,
    }
    assert all(sum(r.x[3:]) == 1 for r in samples)
    pilot = runner.Plan("mock", "v1", "cpu", "test only", quota=1)
    monkeypatch.setattr(runner, "generate", lambda plan, text: Result("0"))
    runner.run(workspace, "pilot", pilot, execute=True)
    with pytest.raises(ValueError, match="scoring versions"):
        snapshot.stage(workspace, "mixed", ["check", "pilot"])


def test_reference_values_from_prompt_text():
    """Recalculate labels from the rendered question, independent of generator inputs."""
    for row in load_prompts(ROOT, SOURCE):
        family = int(row["family_id"].split("-")[-1])
        task, prompt, answer = row["task"], row["prompt"], row["reference"]
        numbers = list(map(int, re.findall(r"\d+", prompt)))
        a, b, c = (numbers + [0, 0])[:3]
        if task == "arithmetic":
            values = [
                a + b,
                b - a - a,
                a * b,
                a // b,
                a - b,
                a + a + b + b,
                a * b + c,
                divmod(b, a)[1],
                a - b * c,
                (a + b + c) / 3,
            ]
            assert int(answer) == values[family], row["prompt_id"]
        elif task == "classification":
            labels = [
                a < b,
                b >= a,
                a % 2 == 0,
                a <= b,
                b >= a,
                b <= a <= c,
                a % 2 != 0,
                c < a or c > b,
                a - b >= c,
                abs(a - b) <= c,
            ]
            assert answer == ("yes" if labels[family] else "no"), row["prompt_id"]
        elif task == "extraction":
            codes = re.findall(r"[KRT]\d{3}", prompt)
            position = [1, 0, -1, 1, -1, 0, 1, 2, 0, 1][family]
            assert answer == codes[position]
        else:
            description = prompt.split(" Return")[0]
            obj = json.loads(answer)
            types = {"string": str, "integer": int, "boolean": bool}
            schema = dict(re.findall(r"(\w+) \((\w+)\)", prompt))
            assert obj.keys() == schema.keys()
            for key, value in obj.items():
                assert type(value) is types[schema[key]]
                if type(value) is str:
                    assert value in description
                elif type(value) is int:
                    assert re.search(rf"\b{value}\b", description)
                elif key == "muted":
                    assert value == ("off" in description)
                elif key == "alert":
                    assert value == (b > 20)
                else:
                    assert value == (" on" in description)
