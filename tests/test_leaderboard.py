import csv
import io
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from evalbench.services import overview
from evalbench.services.leaderboard import export_csv, ranking, workloads
from evalbench.services.overview import Release, Result

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"
A = Result(
    provider="local",
    model="Alpha",
    revision="1",
    task="Math",
    source="sample",
    scorer="exact",
    workload_sha256="a" * 64,
    conditions="CPU",
    collected="2025-01-02",
    prompts=100,
    scheduled=100,
    issued=100,
    succeeded=100,
    scored=100,
    correct=80,
    median_ms=40,
    p95_ms=50,
    quality_low=0.70,
    quality_high=0.88,
    usd_per_1000=2,
    price_version="v1",
)
B = replace(A, model="Beta", provider="other", p95_ms=47, usd_per_1000=0)
C = replace(A, model="Gamma", correct=72, usd_per_1000=None, price_version=None)
D = replace(
    A,
    model="Delta",
    scored=50,
    correct=50,
    quality_low=None,
    quality_high=None,
    p95_ms=None,
    issued=70,
    succeeded=50,
)
RELEASE = Release("v1", "2025-01-03", (A, B, C, D))


def test_ties_and_missing():
    rows = [C, D, B, A]
    assert ranking(rows, "Quality") == [(1, A), (1, B), (3, C), (None, D)]
    assert ranking(rows, "P95 latency") == [(1, B), (2, A), (2, C), (None, D)]
    assert ranking(rows, "Cost per 1,000") == [(1, B), (2, A), (2, D), (None, C)]
    assert ranking(rows, "Reliability")[-1] == (None, D)
    assert all(
        rank is None
        for rank, _ in ranking([A, replace(B, price_version="v2")], "Cost per 1,000")
    )


def test_separate_workloads():
    older = replace(A, collected="2025-01-01")
    changed = replace(C, workload_sha256="b" * 64)
    release = replace(RELEASE, rows=(A, older, changed, B, replace(D, task="Reading")))
    assert workloads(release, "Math") == [[A, B], [changed]]
    with pytest.raises(ValueError):
        ranking([A, changed], "Quality")


@pytest.mark.parametrize(
    "changes",
    [
        {"quality_high": None},
        {"quality_high": 1.1},
        {"quality_low": 0.81},
        {"quality_low": 0.8, "quality_high": 0.8},
        {"p95_ms": 39},
        {"p95_ms": float("inf")},
        {"scored": 99},
        {"price_version": 42},
    ],
)
def test_invalid_fields(changes):
    with pytest.raises(ValueError):
        replace(A, **changes).validate(date(2025, 1, 3))


def test_csv(monkeypatch):
    monkeypatch.setattr(overview, "APPROVED_SHA256", "a" * 64)
    rows = ranking([replace(C, model="=example"), B], "Cost per 1,000")
    data = export_csv(RELEASE, "Cost per 1,000", rows, ["other", "local"])
    first, second = csv.DictReader(io.StringIO(data))
    assert first["provider_filter"] == '["local", "other"]'
    assert first["overview_sha256"] == "a" * 64
    assert first["method"] and first["app_version"]
    assert first["model"] == "Beta" and first["usd_per_1000"] == "0"
    assert first["release"] == "v1" and first["quality_low"] == "0.7"
    assert second["rank"] == second["usd_per_1000"] == ""
    assert second["model"] == "'=example"


def board(monkeypatch, release):
    monkeypatch.setattr(overview, "load_release", lambda path: release)
    app = AppTest.from_file(str(APP), default_timeout=20)
    app.session_state["section"] = "Leaderboard"
    app.run()
    assert not app.exception
    return app


def test_empty_board(monkeypatch):
    app = board(monkeypatch, None)
    assert not app.dataframe and not app.get("download_button")
    assert "Rankings will appear" in app.info[-1].value


def test_interactive_board(monkeypatch):
    app = board(monkeypatch, RELEASE)
    assert len(app.get("download_button")) == 1
    assert list(app.dataframe[0].value["Model"]) == ["Alpha", "Beta", "Gamma", "Delta"]
    assert app.selectbox[-1].value != app.selectbox[-2].value
    next(s for s in app.selectbox if s.label == "Rank by").select("P95 latency").run()
    assert not app.exception
    assert app.dataframe[0].value["Model"].iloc[0] == "Beta"
    app.multiselect[0].select("other").run()
    assert not app.exception
    assert list(app.dataframe[0].value["Provider"]) == ["other"]
    assert not any(s.label == "First model" for s in app.selectbox)
