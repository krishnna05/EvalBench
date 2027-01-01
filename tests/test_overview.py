import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from evalbench.services import overview, publication

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"
ROW = dict(
    provider="test",
    model="Alpha",
    revision="v1",
    task="Arithmetic",
    source="example",
    scorer="exact",
    workload_sha256="a" * 64,
    conditions="CPU",
    collected="2025-01-02",
    prompts=5,
    scheduled=10,
    issued=10,
    succeeded=10,
    scored=10,
    correct=8,
    median_ms=124.5,
    usd_per_1000=4,
    price_version="test",
)


def approved(tmp_path, monkeypatch, examples, **changes):
    monkeypatch.setattr(publication, "APPROVED_SOURCES", {"example": publication.Approval()})
    doc = dict(
        schema="overview-v1",
        version="example",
        published="2025-01-03",
        scope="public",
        publish_results=True,
        publish_text=False,
        rows=examples,
    )
    doc.update(changes)
    path = tmp_path / "overview.json"
    raw = json.dumps(doc).encode()
    path.write_bytes(raw)
    monkeypatch.setattr(overview, "APPROVED_SHA256", hashlib.sha256(raw).hexdigest())
    return path


def test_no_fallback(tmp_path, monkeypatch):
    path = tmp_path / "missing"
    monkeypatch.setattr(overview, "APPROVED_SHA256", None)
    assert overview.load_release(path) is None
    path = approved(tmp_path, monkeypatch, [ROW])
    path.write_bytes(b"{}")
    with pytest.raises(ValueError):
        overview.load_release(path)
    app = AppTest.from_file(str(APP), default_timeout=20).run()
    assert not app.exception and "verification failed" in app.error[0].value
    assert not app.selectbox


@pytest.mark.parametrize(
    "changes",
    [
        {"scope": "fixture"},
        {"scope": "private"},
        {"publish_results": False},
        {"publish_text": True},
        {"response": "private"},
        {"rows": [dict(ROW, source="unknown")]},
        {"rows": [dict(ROW, prompt="private")]},
        {"published": "20250103"},
        {"rows": [ROW, ROW]},
        {"rows": [dict(ROW, correct=11)]},
        {"rows": [dict(ROW, median_ms=-1)]},
        {"rows": [dict(ROW, usd_per_1000=float("nan"))]},
        {"rows": [dict(ROW, price_version=None)]},
        {"rows": [dict(ROW, collected="2026-01-01")]},
    ],
)
def test_reject_bad_release(tmp_path, monkeypatch, changes):
    path = approved(tmp_path, monkeypatch, [ROW], **changes)
    with pytest.raises(ValueError):
        overview.load_release(path)


@pytest.mark.parametrize("source", ["pilot-v1", "fixture", "synthetic"])
def test_reserved_sources_cannot_be_approved(tmp_path, monkeypatch, source):
    path = approved(tmp_path, monkeypatch, [dict(ROW, source=source)])
    monkeypatch.setitem(publication.APPROVED_SOURCES, source, publication.Approval())
    with pytest.raises(ValueError, match="verify"):
        overview.load_release(path)


def test_duplicate_nested_field(tmp_path, monkeypatch):
    path = approved(tmp_path, monkeypatch, [ROW])
    raw = path.read_bytes().replace(b'"source":', b'"source":"pilot-v1","source":')
    path.write_bytes(raw)
    monkeypatch.setattr(overview, "APPROVED_SHA256", hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError, match="verify"):
        overview.load_release(path)


@pytest.mark.parametrize(
    "change",
    [
        dict(scorer="other"),
        dict(conditions="GPU"),
        dict(workload_sha256="b" * 64),
        dict(scored=9),
        dict(source="other"),
    ],
)
def test_hide_unmatched_trend(change):
    current = overview.Result(**ROW)
    other = replace(current, collected="2025-01-01", **change)
    release = overview.Release("test", "2025-01-03", (other, current))
    assert release.select(current.task, current.identity) == (current, None)


def test_dashboard(tmp_path, monkeypatch):
    rows = [
        ROW,
        dict(ROW, collected="2025-01-01", correct=6),
        dict(ROW, model="Beta", succeeded=9, scored=9, price_version=None, usd_per_1000=None),
        dict(
            ROW,
            task="Extraction",
            issued=0,
            succeeded=0,
            scored=0,
            correct=0,
            median_ms=None,
            usd_per_1000=0,
        ),
    ]
    release = overview.load_release(approved(tmp_path, monkeypatch, rows))
    monkeypatch.setattr(overview, "load_release", lambda path: release)
    app = AppTest.from_file(str(APP), default_timeout=20).run()
    assert not app.exception
    assert any("Model versions **2**" in m.value for m in app.markdown)
    assert any("5 distinct prompts" in m.value for m in app.markdown)
    assert [m.value for m in app.metric[-4:]] == ["80.0%", "124.5 ms", "100.0%", "$4.0000"]
    assert app.metric[-4].delta == "+20.0 pp"
    assert any("above your request budget" in m.value for m in app.markdown)
    app.number_input[0].set_value(200).run()
    assert any("within your request budget" in m.value for m in app.markdown)
    app.selectbox[1].select(("test", "Beta", "v1")).run()
    assert [m.value for m in app.metric[-2:]] == ["90.0%", "—"]
    assert not app.metric[-4].delta
    app.selectbox[0].select("Extraction").run()
    assert not app.exception
    assert [m.value for m in app.metric[-4:]] == ["—", "—", "—", "$0"]
