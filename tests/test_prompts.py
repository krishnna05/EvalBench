import csv
import io
from collections import Counter
from pathlib import Path
from shutil import copyfile

import pyarrow.parquet as pq
import pytest

from evalbench.pipelines.prompts import load_prompts, validate_rows, write_parquet

ROOT = Path(__file__).resolve().parents[1]
CSV = Path("data/sample/pilot-v1.csv")
REGISTER = Path("configs/sources.toml")
SOURCE = "pilot-v1"


@pytest.fixture
def workspace(tmp_path):
    for path in (CSV, REGISTER):
        (tmp_path / path.parent).mkdir(parents=True)
        copyfile(ROOT / path, tmp_path / path)
    return tmp_path


def test_pilot_contract(workspace):
    rows = load_prompts(workspace, SOURCE)
    assert Counter(row["split"] for row in rows) == {"train": 6, "validation": 6, "test": 6}
    assert len({row["family_id"] for row in rows}) == 9
    assert all(row["source_id"] == SOURCE for row in rows)
    assert not (workspace / "data/processed").exists()


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("prompt_id", "id", "columns"),
        ("ar-002", "ar-001", "Duplicate"),
        ("ar-002", "../file", "identifier"),
        ("136 plus 59", "47  PLUS 28", "Duplicate"),
        ("addition,train", "addition,test", "Family"),
        ("subtraction,validation", "subtraction,dev", "Unknown"),
        ("arithmetic", "unknown", "Unknown"),
        ("integer.,75", "integer.,", "Missing"),
        ("integer.,75", "integer.,75.0", "integer"),
        ("code.,B07", "code.,B08", "extraction"),
        ("47 plus", "A" * 2049, "text"),
        ("47 plus", "47\tplus", "text"),
        ("47 plus", "47,plus", "extra"),
    ],
)
def test_malformed_rows(old, new, reason):
    data = (ROOT / CSV).read_text(encoding="utf-8").replace(old, new, 1)
    with pytest.raises(ValueError, match=reason):
        validate_rows(csv.DictReader(io.StringIO(data)))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("allow_offline = true", "allow_offline = false"),
        ("publish_text = false", "publish_text = true"),
        ("publish_results = false", "publish_results = true"),
        ("schema_version = 1", "schema_version = 2"),
        ("license =", "unknown ="),
        ("rows = 18", "rows = 17"),
    ],
)
def test_register_restrictions(workspace, old, new):
    register = workspace / REGISTER
    register.write_text(register.read_text().replace(old, new), encoding="utf-8")
    with pytest.raises(ValueError):
        write_parquet(workspace, SOURCE)
    assert not (workspace / "data/processed").exists()


def test_unknown_source(workspace):
    with pytest.raises(ValueError, match="Unknown source"):
        load_prompts(workspace, "../pilot-v1")


def test_offline_round_trip_and_tamper_protection(workspace):
    path = write_parquet(workspace, SOURCE)
    table = pq.read_table(path)
    assert table.to_pylist() == load_prompts(workspace, SOURCE)
    assert table.schema.metadata[b"scope"] == b"offline"
    assert table.schema.metadata[b"evalbench.schema"] == b"prompts-v1"
    original = path.read_bytes()
    (workspace / CSV).write_text("unreviewed text", encoding="utf-8")
    with pytest.raises(ValueError, match="reviewed content"):
        write_parquet(workspace, SOURCE)
    assert path.read_bytes() == original
