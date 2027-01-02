import hashlib
import json
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from evalbench.pipelines import export, features, train
from evalbench.services import overview, prediction, pricing, publication

ROOT = Path(__file__).resolve().parents[1]
CATALOG = pricing.load_catalog(ROOT / "configs/pricing.toml")
RATE = next(iter(CATALOG.rates.values()))
RESULT = overview.Result(
    provider="OpenAI",
    model=RATE.model,
    revision=RATE.revision,
    task="arithmetic",
    source="sample",
    scorer="exact",
    workload_sha256="a" * 64,
    conditions="API",
    collected="2026-05-01",
    prompts=60,
    scheduled=60,
    issued=60,
    succeeded=55,
    scored=55,
    correct=42,
    median_ms=45,
    usd_per_1000=None,
    price_version=None,
)
RELEASE = overview.Release("v1", "2026-05-03", (RESULT,))


@pytest.fixture
def bundle(monkeypatch):
    policy = publication.Approval(predictor=True)
    monkeypatch.setattr(publication, "APPROVED_SOURCES", {"sample": policy})
    models = {}
    for key, value in zip(prediction.TARGETS, (80, 250, 0.2), strict=True):
        models[key] = dict(
            kind="forest",
            bias=0,
            trees=[[0, 100, value / 2, value]] * 32,
            loss=0.1,
            baseline=0.2,
            prompts=30,
            importance={k: 0.1 for k in prediction.IMPORTANCE},
            bounds={"arithmetic": [[10, 200], [10, 300], [2, 50]]},
        )
    models["failure"]["calibration_reviewed"] = True
    models["elapsed_ms"]["intervals"] = {
        "arithmetic": dict(independent=True, prompts=50, radius=10, coverage=0.92)
    }
    return dict(
        schema="predictor-v1",
        scope="public",
        publish=True,
        release="v1",
        source_scope="private",
        report_sha256="a" * 64,
        source="sample",
        conditions="API",
        identity=list(RESULT.identity),
        features=list(prediction.FEATURES),
        models=models,
    )


def pin(path, bundle, monkeypatch):
    data = json.dumps(bundle).encode()
    path.write_bytes(data)
    monkeypatch.setattr(prediction, "APPROVED_SHA256", hashlib.sha256(data).hexdigest())


def test_predict(tmp_path, monkeypatch, bundle):
    path = tmp_path / "predictor.json"
    pin(path, bundle, monkeypatch)
    model = prediction.load_bundle(path, RELEASE)
    results = prediction.predict(model, "arithmetic", 100, 100, 10)
    assert results == {
        "elapsed_ms": (80, (70, 90)),
        "output_tokens": (250, None),
        "failure": (0.2, None),
    }
    assert prediction.derived_cost(model, results, CATALOG, 1000) == Decimal(".00625")
    assert prediction.derived_cost(model, results, CATALOG, 0) is None
    assert prediction.derived_cost(model, {}, CATALOG, 1000) is None
    model["identity"][0] = "local"
    assert prediction.derived_cost(model, results, CATALOG, 1000) is None
    assert prediction.predict(model, "classification", 100, 100, 10) == {}
    assert prediction.predict(model, "arithmetic", 201, 201, 10) == {}
    with pytest.raises(ValueError):
        prediction.predict(model, "arithmetic", 20, 5, 10)
    del model["models"]["failure"]
    assert "failure" not in prediction.predict(model, "arithmetic", 99, 99, 10)


@pytest.mark.parametrize(
    "issue",
    [
        "checksum",
        "schema",
        "scope",
        "missing",
        "source",
        "version",
        "features",
        "weak",
        "bad_index",
        "deep",
        "nan",
        "calibration",
        "interval",
        "negative",
        "identity",
    ],
)
def test_reject(tmp_path, monkeypatch, bundle, issue):
    path = tmp_path / "predictor.json"
    model = bundle["models"]["failure"]
    if issue == "schema":
        bundle["schema"] = "other"
    elif issue == "scope":
        bundle["source_scope"] = "synthetic"
    elif issue == "source":
        bundle["source"] = "unknown"
    elif issue == "version":
        bundle["release"] = "v0"
    elif issue == "features":
        bundle["features"].reverse()
    elif issue == "weak":
        model["loss"] = model["baseline"]
    elif issue == "bad_index":
        model["trees"][0][0] = len(prediction.FEATURES)
    elif issue == "deep":
        for _ in range(5):
            model["trees"][0] = [0, 1, 0, model["trees"][0]]
    elif issue == "nan":
        model["trees"][0] = float("nan")
    elif issue == "calibration":
        model.pop("calibration_reviewed")
    elif issue == "interval":
        bundle["models"]["elapsed_ms"]["intervals"]["arithmetic"]["coverage"] = 0.6
    elif issue == "negative":
        model["trees"][0] = -0.25
    elif issue == "identity":
        bundle["identity"][2] = "unreviewed"
    pin(path, bundle, monkeypatch)
    if issue == "checksum":
        path.write_bytes(b"changed")
    if issue == "missing":
        path.unlink()
    with pytest.raises(ValueError, match="verification"):
        prediction.load_bundle(path, RELEASE)


@pytest.mark.parametrize("location", ["root", "model", "interval", "policy"])
def test_predictor_publication(tmp_path, monkeypatch, bundle, location):
    path = tmp_path / "predictor.json"
    model = bundle["models"]["elapsed_ms"]
    if location == "policy":
        monkeypatch.setitem(publication.APPROVED_SOURCES, "sample", publication.Approval())
    elif location == "root":
        bundle["prompt"] = "private"
    elif location == "model":
        model["response"] = "private"
    else:
        model["intervals"]["arithmetic"]["reference"] = "private"
    pin(path, bundle, monkeypatch)
    with pytest.raises(ValueError, match="verification"):
        prediction.load_bundle(path, RELEASE)


def test_export_parity():
    pytest.importorskip("sklearn")
    pytest.importorskip("xgboost")
    rows, _ = features.synthetic()
    groups = features.partition(rows)
    for name in ("elapsed_ms", "failure"):
        x, y, _ = train.sample(groups["train"], name)
        for _, model in train.candidates(name == "failure", 42):
            model.fit(x, y)
            portable = export.convert(model, name)
            expected = export.predictions(model, x, name)
            actual = [prediction.evaluate(portable, row, name) for row in x]
            np.testing.assert_allclose(actual, expected, rtol=1e-5, atol=1e-5)


def test_staging(tmp_path, monkeypatch):
    pytest.importorskip("sklearn")
    pytest.importorskip("xgboost")
    report = train.run(tmp_path, "demo", fixture=True)
    path = export.stage(tmp_path, "demo")
    data = json.loads(path.read_bytes())
    assert not data["publish"] and data["scope"] == "review"
    assert data["report_sha256"] == hashlib.sha256(report.read_bytes()).hexdigest()
    assert set(data["models"]) == set(prediction.TARGETS)
    pin(path, data, monkeypatch)
    with pytest.raises(ValueError):
        prediction.load_bundle(path, RELEASE)


def test_view(monkeypatch, bundle):
    app = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30)
    app.session_state["section"] = "Predictions"
    app.run()
    assert not app.exception and "No predictor" in app.info[-1].value
    monkeypatch.setattr(overview, "load_release", lambda path: RELEASE)
    monkeypatch.setattr(prediction, "load_bundle", lambda path, release: bundle)
    app.run()
    assert not app.exception
    for field, value in zip(app.number_input[-4:], (100, 100, 10, 1000), strict=True):
        field.set_value(value)
    next(
        button for button in app.button if button.label == "Estimate performance"
    ).click().run()
    assert not app.exception
    assert [m.value for m in app.metric[-4:]] == ["80.0", "250.0", "20.0%", "$0.00625"]
    assert len(app.dataframe) == 3
