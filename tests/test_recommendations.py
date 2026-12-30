from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from evalbench.services import overview
from evalbench.services.recommendations import Preferences, recommend

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"
P = Preferences(100, 30000, "Interactive", 2000, 80, 95, 50)
A = overview.Result(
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
    correct=90,
    median_ms=100,
    p95_ms=150,
    usd_per_1000=2,
    price_version="v1",
)
B = replace(A, model="Beta", correct=80, usd_per_1000=1)
C = replace(A, model="Gamma", correct=80, usd_per_1000=2)
D = replace(A, model="Delta", usd_per_1000=4)


def test_tradeoffs():
    result = recommend([C, D, B, A], P, "v1")
    assert [c.row for c in result.ranked] == [B, A, C]
    assert result.ranked[0].score == Fraction(3, 4)
    assert result.ranked[0].monthly == 30
    assert result.frontier == {A.identity, B.identity}
    assert result.excluded[0][0] == D
    assert recommend([A, B], replace(P, quality_weight=100), "v1").ranked[0].row == A
    assert recommend([A, B], replace(P, quality_weight=0), "v1").ranked[0].row == B
    assert recommend([A, B], replace(P, quality_weight=75), "v1").ranked[0].row == A


def test_equal_frontier_and_dominance():
    twin = replace(A, model="Twin")
    costly = replace(A, model="Costly", usd_per_1000=3)
    result = recommend([twin, C, costly, A], P, "v1")
    assert result.frontier == {A.identity, twin.identity}
    assert result.ranked[0].row == A
    assert result.ranked[0].score == result.ranked[1].score


def test_boundaries():
    boundary = replace(A, succeeded=95, scored=95, correct=76, p95_ms=2000)
    assert recommend([boundary], replace(P, budget=60), "v1").ranked
    assert not recommend([boundary], replace(P, budget=59), "v1").ranked
    assert not recommend([boundary], replace(P, quality_floor=81), "v1").ranked
    assert not recommend([boundary], replace(P, reliability_floor=96), "v1").ranked
    assert not recommend([boundary], replace(P, max_ms=1999), "v1").ranked
    assert recommend([boundary], replace(P, use_case="Batch", max_ms=100), "v1").ranked


def test_zero_budget():
    free = replace(A, usd_per_1000=0)
    result = recommend([free, B, replace(C, usd_per_1000=None)], replace(P, budget=0), "v1")
    assert len(result.ranked) == 1 and result.ranked[0].score == Fraction(95, 100)
    assert len(result.excluded) == 2


def test_no_match_and_missing_evidence():
    row = replace(
        A,
        issued=90,
        succeeded=90,
        scored=88,
        correct=50,
        p95_ms=None,
        usd_per_1000=None,
        price_version=None,
    )
    result = recommend([row], P, None)
    assert not result.ranked and not result.frontier
    assert len(result.excluded[0][1]) == 4
    assert not recommend([A], P, "other").ranked
    assert not recommend(
        [replace(A, median_ms=None)], replace(P, use_case="Batch"), "v1"
    ).ranked
    assert not recommend([], P, None).ranked


@pytest.mark.parametrize(
    "changes",
    [
        dict(task="Extraction"),
        dict(scorer="other"),
        dict(conditions="GPU"),
        dict(workload_sha256="b" * 64),
    ],
)
def test_different_workloads(changes):
    with pytest.raises(ValueError):
        recommend([A, replace(B, **changes)], P, "v1")


@pytest.mark.parametrize(
    "changes",
    [
        dict(requests=0),
        dict(budget=-1),
        dict(max_ms=0),
        dict(use_case="unknown"),
        dict(quality_floor=101),
        dict(reliability_floor=-1),
        dict(quality_weight=True),
        dict(quality_weight=101),
    ],
)
def test_invalid(changes):
    with pytest.raises(ValueError):
        replace(P, **changes)


def app_for(monkeypatch, release):
    monkeypatch.setattr(overview, "load_release", lambda path: release)
    app = AppTest.from_file(str(APP), default_timeout=30)
    app.session_state["section"] = "Recommendations"
    app.run()
    assert not app.exception
    return app


def test_no_release(monkeypatch):
    app = app_for(monkeypatch, None)
    assert "approved benchmark" in app.info[0].value
    assert not app.dataframe
    next(b for b in app.button if b.label == "Edit workload").click().run()
    assert app.session_state["section"] == "Budget planner"
    app.number_input[0].set_value(70)
    next(b for b in app.button if b.label == "Find a model").click().run()
    assert app.session_state["section"] == "Recommendations"
    assert any("USD 70 per month" in t.value for t in app.text)


def test_interactive_results(monkeypatch):
    release = overview.Release("demo", "2025-01-03", (A, B, C, D))
    app = app_for(monkeypatch, release)
    assert list(app.dataframe[0].value["Model"]) == ["Beta", "Alpha", "Gamma"]
    assert list(app.dataframe[0].value["Trade-off"]) == ["Frontier", "Frontier", "Dominated"]
    app.slider[0].set_value(100).run()
    assert app.dataframe[0].value["Model"].iloc[0] == "Alpha"
    assert app.metric[3].value == "$60.00"
    next(b for b in app.button if b.label == "Edit workload").click().run()
    app.number_input[0].set_value(10)
    next(b for b in app.button if b.label == "Find a model").click().run()
    assert not app.exception
    assert app.slider[0].value == 100
    assert "No model meets" in app.warning[0].value
    assert len(app.dataframe[0].value) == 4
