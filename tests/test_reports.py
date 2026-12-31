import json
from decimal import Decimal
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from evalbench.services import pricing, reports

ROOT = Path(__file__).resolve().parents[1]


def test_budget_replay():
    raw = reports.budget_report(60, 1000, 30)
    data = json.loads(raw)
    inputs = data["filters"]
    assert raw == reports.budget_report(
        inputs["monthly_usd"], inputs["requests_per_day"], inputs["days"]
    )
    assert Decimal(data["results"]["usd_per_1000"]) == 2
    assert data["schema"] == "evalbench-report-v1"
    assert data["provenance"]["method"] in (ROOT / "METHODOLOGY.md").read_text("utf-8")


def test_cost_report():
    catalog = pricing.load_catalog(ROOT / "configs/pricing.toml")
    base, other, _ = catalog.rates.values()
    scenario = pricing.Scenario(1000, 250, 1000, 30)
    raw = reports.cost_report(60, scenario, catalog, base, other, Decimal(80))
    data = json.loads(raw)
    assert data["filters"]["baseline"] == base.sku
    assert data["provenance"]["catalog"] == catalog.version
    results = data["results"]
    assert Decimal(results["monthly_savings_usd"]) == Decimal("131.25")
    assert Decimal(results["estimates"][0]["inr"]["Monthly"]) == 15000
    assert results["quality"] is None


def test_invalid_exports(monkeypatch):
    with pytest.raises(ValueError):
        reports.report("test", {}, {"value": float("nan")}, limits="")
    monkeypatch.setattr(reports, "MAX_BYTES", 10)
    with pytest.raises(ValueError, match="Narrow"):
        reports.budget_report(60, 1000, 30)


@pytest.mark.parametrize("section", ["Methodology", "Budget planner"])
def test_download_without_release(section, monkeypatch):
    monkeypatch.setattr("evalbench.services.overview.load_release", lambda path: None)
    app = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30)
    app.session_state["section"] = section
    app.run()
    assert not app.exception
    assert len(app.get("download_button")) == 1
    if section == "Methodology":
        assert "Replay a report" in [e.label for e in app.expander]
