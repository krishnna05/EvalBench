import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from evalbench.services import history, overview, publication

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"
RESULT = overview.Result(
    provider="example",
    model="Test",
    revision="1",
    task="Math",
    source="test",
    scorer="exact",
    workload_sha256="b" * 64,
    conditions="CPU",
    collected="2025-01-01",
    prompts=50,
    scheduled=50,
    issued=50,
    succeeded=49,
    scored=49,
    correct=30,
    median_ms=10,
    usd_per_1000=1,
    price_version="v1",
)
RELEASE = overview.Release("demo", "2025-01-02", (RESULT,))


@pytest.fixture
def document(monkeypatch):
    policy = publication.Approval("Test only", frozenset(history.TEXT_FIELDS))
    monkeypatch.setattr(publication, "APPROVED_SOURCES", {"test": policy})
    records = [
        dict(
            id=f"r{i}",
            prompt_id=f"p{i}",
            summary=0,
            category="A" if i < 4 else "B",
            repetition=1,
            status="success",
            score=i % 2,
            input_tokens=n,
            output_tokens=5,
            elapsed_ms=n * 2,
            cost_usd=None if i == 1 else 0,
        )
        for i, n in enumerate([1, 2, 3, 4, 100])
    ]
    return dict(
        schema="history-v1",
        scope="public",
        version="demo",
        overview_sha256="a" * 64,
        publish_results=True,
        publish_text=True,
        sources={
            "test": dict(
                license="Test only",
                publish_results=True,
                text_fields=["prompt", "reference", "response"],
            )
        },
        records=records,
        texts={
            "r0": {
                "prompt": "Example prompt",
                "reference": "10",
                "response": "<b>literal text</b>",
            }
        },
    )


def pin(tmp_path, monkeypatch, doc):
    raw = json.dumps(doc).encode()
    (tmp_path / "history.json").write_bytes(raw)
    monkeypatch.setattr(overview, "APPROVED_SHA256", "a" * 64)
    monkeypatch.setattr(history, "APPROVED_SHA256", hashlib.sha256(raw).hexdigest())


def test_pins(tmp_path, monkeypatch, document):
    monkeypatch.setattr(history, "APPROVED_SHA256", None)
    assert history.load_history(tmp_path, RELEASE) is None
    pin(tmp_path, monkeypatch, document)
    assert history.load_history(tmp_path, None) is None
    assert len(history.load_history(tmp_path, RELEASE).records) == 5
    (tmp_path / "history.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="verify"):
        history.load_history(tmp_path, RELEASE)


@pytest.mark.parametrize(
    "issue",
    [
        "private",
        "rights",
        "field",
        "unlinked",
        "duplicate",
        "extra",
        "nan",
        "score",
        "tokens",
        "counts",
        "overview",
        "source",
        "version",
        "summary",
        "status",
    ],
)
def test_refuse_invalid(tmp_path, monkeypatch, document, issue):
    first = document["records"][0]
    if issue == "private":
        document["scope"] = "private"
    elif issue == "rights":
        document["publish_text"] = False
    elif issue == "field":
        document["sources"]["test"]["text_fields"] = ["prompt"]
    elif issue == "unlinked":
        document["texts"]["missing"] = {"prompt": "private"}
    elif issue == "duplicate":
        document["records"].append(first)
    elif issue == "extra":
        first["response"] = "private"
    elif issue == "nan":
        first["elapsed_ms"] = float("nan")
    elif issue == "score":
        first["score"] = True
    elif issue == "tokens":
        first["input_tokens"] = -1
    elif issue == "counts":
        first["status"] = "failed"
    elif issue == "overview":
        document["overview_sha256"] = "b" * 64
    elif issue == "source":
        document["sources"]["test"]["publish_results"] = False
    elif issue == "version":
        document["version"] = "wrong"
    elif issue == "summary":
        first["summary"] = -1
    elif issue == "status":
        first["status"] = "unexpected"
    pin(tmp_path, monkeypatch, document)
    with pytest.raises(ValueError, match="verify"):
        history.load_history(tmp_path, RELEASE)


def test_distribution_and_correlation(document):
    rows = history.parse_history(document, RELEASE).records
    bins, outliers = history.distribution(rows, "elapsed_ms")
    assert sum(count for label, count in bins) == 5
    assert outliers == {"r4"}
    assert history.distribution(rows, "score") == ([("0", 3), ("1", 2)], None)
    assert history.distribution(rows[1:2], "cost_usd") == ([], None)
    assert history.correlation(rows, "input_tokens", "elapsed_ms") == pytest.approx((5, 1))
    assert history.correlation(rows, "input_tokens", "output_tokens") == (5, None)
    assert history.correlation(rows, "input_tokens", "cost_usd") == (4, None)
    assert history.correlation(rows[:2], "input_tokens", "elapsed_ms") == (2, None)
    with pytest.raises(ValueError, match="summary"):
        history.parse_history(document, replace(RELEASE, rows=(replace(RESULT, correct=0),)))


@pytest.mark.parametrize(
    "policy",
    [
        publication.Approval(),
        publication.Approval("Test only", frozenset({"prompt"})),
        publication.Approval("Different license", frozenset(history.TEXT_FIELDS)),
    ],
)
def test_history_cannot_grant_itself_rights(tmp_path, monkeypatch, document, policy):
    monkeypatch.setitem(publication.APPROVED_SOURCES, "test", policy)
    pin(tmp_path, monkeypatch, document)
    with pytest.raises(ValueError, match="verify"):
        history.load_history(tmp_path, RELEASE)


@pytest.mark.parametrize("location", ["root", "license", "unused", "duplicate", "disabled"])
def test_hidden_history_fields(tmp_path, monkeypatch, document, location):
    rights = document["sources"]["test"]
    if location == "root":
        document["response"] = "private"
    elif location == "license":
        rights["prompt"] = "private"
    elif location == "unused":
        document["sources"]["unused"] = rights
    elif location == "duplicate":
        rights["text_fields"].append("prompt")
    else:
        document.update(publish_text=False, texts={})
    pin(tmp_path, monkeypatch, document)
    with pytest.raises(ValueError, match="verify"):
        history.load_history(tmp_path, RELEASE)


def explorer(monkeypatch, release):
    monkeypatch.setattr(overview, "load_release", lambda path: release)
    app = AppTest.from_file(str(APP), default_timeout=20)
    app.session_state["section"] = "Explorer"
    app.run()
    assert not app.exception
    return app


def test_empty(monkeypatch):
    app = explorer(monkeypatch, None)
    assert "No historical" in app.info[-1].value
    assert not app.dataframe


def test_drilldown(monkeypatch, document):
    exports = []

    def capture(kind, builder, *args, **kwargs):
        exports.append(builder(*args, **kwargs))

    monkeypatch.setattr("evalbench.views.explorer.download", capture)
    data = history.parse_history(document, RELEASE)
    monkeypatch.setattr("evalbench.views.explorer.load_history", lambda folder, release: data)
    app = explorer(monkeypatch, RELEASE)
    assert any(t.value == "<b>literal text</b>" for t in app.text)
    assert not any("Example prompt" in str(t.value) for t in app.dataframe)
    assert list(app.dataframe[1].value["Missing"]) == [0, 0, 0, 0, 1]
    app.checkbox[0].check().run()
    assert not app.exception
    assert app.selectbox[-1].options == ["r4"]
    assert not any("Example prompt" in t.value for t in app.text)
    app.multiselect[0].select("A").run()
    assert not app.exception
    assert len(app.selectbox[-1].options) == 4
    assert json.loads(exports[-1])["filters"]["categories"] == ["A"]
    for data in exports:
        assert b"literal text" not in data and b"Example prompt" not in data


def test_numeric_only_pages(monkeypatch, document):
    document["publish_text"] = False
    document["texts"] = {}
    document["sources"]["test"]["text_fields"] = []
    document["records"] = [
        dict(document["records"][0], id=f"r{i:02}", prompt_id=f"p{i:02}", score=i % 2)
        for i in range(26)
    ]
    data = history.parse_history(document, RELEASE)
    monkeypatch.setattr("evalbench.views.explorer.load_history", lambda folder, release: data)
    app = explorer(monkeypatch, RELEASE)
    assert len(app.selectbox[-1].options) == 25
    next(box for box in app.selectbox if box.label == "Page").select(2).run()
    assert not app.exception
    assert app.selectbox[-1].options == ["r25"]
    assert sum(c.value == "No public text available." for c in app.caption) == 3
