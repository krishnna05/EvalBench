from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from evalbench.services import history, overview, publication
from evalbench.services.statistics import compare, holm, sign_test

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


@pytest.fixture(autouse=True)
def approve_sample(monkeypatch):
    policy = publication.Approval(history_license="Example")
    monkeypatch.setattr(publication, "APPROVED_SOURCES", {"sample": policy})


def example():
    a = overview.Result(
        provider="test",
        model="A",
        revision="1",
        task="Math",
        source="sample",
        scorer="exact",
        workload_sha256="a" * 64,
        conditions="CPU",
        collected="2025-01-02",
        prompts=20,
        scheduled=40,
        issued=40,
        succeeded=40,
        scored=40,
        correct=0,
        median_ms=10,
        usd_per_1000=1,
        price_version="v1",
    )
    release = overview.Release("v1", "2025-01-03", (a, replace(a, model="B", correct=20)))
    rows = []
    for i in range(20):
        for rep in (1, 2):
            for model in (0, 1):
                rows.append(
                    dict(
                        id=f"{model}-{i}-{rep}",
                        summary=model,
                        prompt_id=f"q{i}",
                        category="group",
                        repetition=rep,
                        status="success",
                        score=int(i < 10) * model,
                        input_tokens=2,
                        output_tokens=1,
                        elapsed_ms=10 + model * i,
                        cost_usd=0.001,
                    )
                )
    doc = dict(
        schema="history-v1",
        overview_sha256="a" * 64,
        scope="public",
        version="v1",
        publish_results=True,
        records=rows,
        texts={},
        publish_text=False,
        sources={"sample": dict(license="Example", publish_results=True, text_fields=[])},
        comparisons=[
            dict(summaries=[0, 1], independent_prompts=True, exchangeable=["quality"])
        ],
    )
    return release, history.parse_history(doc, release)


def test_hand_checked_pair():
    release, data = example()
    quality, reliability, latency, cost = compare(release, data, 0, 1)
    assert quality.prompts == 20 and quality.difference == 0.5
    assert quality.p == 2 / 1024
    assert quality.adjusted == 8 / 1024
    assert quality.interval[0] < 0.5 < quality.interval[1]
    assert latency.difference == 9.5 and latency.interval and latency.p is None
    assert reliability.interval is cost.p is None
    reverse = compare(release, data, 1, 0)[0]
    assert reverse.difference == -0.5 and reverse.p == quality.p
    assert reverse.interval == pytest.approx(tuple(-v for v in reversed(quality.interval)))
    assert compare(release, replace(data, records=data.records[::-1]), 0, 1)[0] == quality


def test_holm_and_sampling():
    assert holm([0.04, 0.01, 0.03, 0.09]) == pytest.approx([0.09, 0.04, 0.09, 0.09])
    assert holm([None, 0.03, 0.01, None]) == [None, 0.09, 0.04, None]
    assert sign_test(np.array([-1.0, 1.0])) == 1
    values = np.arange(1.0, 22.0)
    assert 0 < sign_test(values) == sign_test(-values) <= 1


def test_unsupported():
    release, data = example()
    unreviewed = compare(release, replace(data, reviews={}), 0, 1)[0]
    assert unreviewed.difference == 0.5 and unreviewed.interval is unreviewed.p is None
    for subset in (data.records[:-1], data.records[:-4], data.records[2:]):
        q = compare(release, replace(data, records=subset), 0, 1)[0]
        assert q.interval is q.p is None
    missing = tuple(
        replace(r, elapsed_ms=None) if r.prompt_id == "q1" else r for r in data.records
    )
    latency = compare(release, replace(data, records=missing), 0, 1)[2]
    assert latency.prompts == 19 and latency.interval is None
    a, b = release.rows
    other = replace(release, rows=(a, replace(b, price_version="v2")))
    assert compare(other, data, 0, 1)[3].difference is None
    small = replace(
        release, rows=tuple(replace(r, prompts=12, scheduled=24) for r in release.rows)
    )
    q = compare(small, replace(data, records=data.records[:48]), 0, 1)[0]
    assert q.interval is None and "Fewer" in q.note


def test_review_rejects_unused_fields():
    release, _ = example()
    review = dict(summaries=[0, 1], independent_prompts=True, exchangeable=[], prompt="hidden")
    with pytest.raises(ValueError):
        history.parse_reviews([review], release, {0, 1})


def test_malformed_pairs():
    release, data = example()
    a, b = release.rows
    with pytest.raises(ValueError):
        compare(release, data, 0, 0)
    with pytest.raises(ValueError):
        compare(replace(release, rows=(a, replace(b, conditions="GPU"))), data, 0, 1)
    with pytest.raises(ValueError):
        compare(release, replace(data, records=data.records + data.records), 0, 1)
    with pytest.raises(ValueError):
        compare(release, replace(data, records=data.records[::2]), 0, 1)
    with pytest.raises(ValueError):
        history.parse_reviews(
            [dict(summaries=[0, 1], independent_prompts=True, exchangeable=["unsupported"])],
            release,
            {0, 1},
        )


def test_lab(monkeypatch):
    release, data = example()
    monkeypatch.setattr(overview, "load_release", lambda path: release)
    monkeypatch.setattr("evalbench.views.lab.load_history", lambda folder, release: data)
    app = AppTest.from_file(str(APP), default_timeout=30)
    app.session_state["section"] = "Statistical lab"
    app.run()
    assert not app.exception
    assert app.dataframe[0].value["Holm p"].iloc[0] == 8 / 1024
    next(s for s in app.selectbox if s.label == "Baseline").select_index(1).run()
    assert not app.exception
    assert app.dataframe[0].value["Difference"].iloc[0] == "-50"
    monkeypatch.setattr("evalbench.views.lab.load_history", lambda folder, release: None)
    app.run()
    assert not app.dataframe and "approved records" in app.info[-1].value


def test_leaderboard_comparison(monkeypatch):
    release, data = example()
    monkeypatch.setattr(overview, "load_release", lambda path: release)
    monkeypatch.setattr("evalbench.views.lab.load_history", lambda folder, release: data)
    app = AppTest.from_file(str(APP), default_timeout=30)
    app.session_state["section"] = "Leaderboard"
    app.session_state["paired_stats"] = True
    app.run()
    assert not app.exception
    assert app.dataframe[-1].value["Difference"].iloc[0] == "-50"
