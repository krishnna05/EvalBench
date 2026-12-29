from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from evalbench.services.overview import Release, Result
from evalbench.services.pricing import Scenario, load_catalog, quality_pairs, savings

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "configs/pricing.toml"
BASE, MINI, PLUS = load_catalog(PATH).rates.values()


def test_prices():
    scenario = Scenario(1000, 250, 1000, 30)
    result = scenario.estimate(BASE)
    assert result.amounts() == {
        "Per request": Decimal("0.00625"),
        "Per 1,000": Decimal("6.25"),
        "Daily": Decimal("6.25"),
        "Monthly": Decimal("187.50"),
        "Annual": 2250,
    }
    assert result.amounts(Decimal("80"))["Monthly"] == 15000
    assert scenario.estimate(MINI).monthly == Decimal("56.25")
    assert savings(scenario, BASE, MINI) == (Decimal("131.25"), Decimal("0.7"))
    assert savings(scenario, BASE, PLUS) == (Decimal("-187.50"), -1)
    free = replace(BASE, input_rate=Decimal(0), output_rate=Decimal(0))
    assert savings(scenario, free, BASE) == (Decimal("-187.50"), None)
    assert Scenario(1, 0, 1, 1).estimate(MINI).monthly == Decimal("0.00000075")


@pytest.mark.parametrize("fx", ["-1", "0", "NaN", "Infinity", "100001"])
def test_exchange_rate(fx):
    with pytest.raises(ValueError):
        Scenario(1, 0, 1, 1).estimate(BASE).amounts(Decimal(fx))


@pytest.mark.parametrize(
    "args",
    [
        (272001, 1, 1, 1),
        (1, 128001, 1, 1),
        (1, 0, 1, 32),
        (0, 0, 1, 1),
        (1, -1, 1, 1),
        (1, 0, 0, 1),
        (True, 1, 1, 1),
    ],
)
def test_unsupported_workload(args):
    with pytest.raises(ValueError):
        Scenario(*args)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('input_rate = "2.50"', ""),
        ('output_rate = "15.00"', 'output_rate = "-1"'),
        ('"4.50"', '"NaN"'),
        ("unit = 1000000", "unit = 1000"),
        ('"standard"', '"batch"'),
        ('"USD"', '"INR"'),
        ("https://openai.com", "https://invalid.example"),
        ("effective = 2026-03-05", "effective = 2025-03-05"),
        ("effective = 2026-04-24", "effective = 2027-04-24"),
    ],
)
def test_invalid_prices(tmp_path, old, new):
    path = tmp_path / "prices.toml"
    path.write_text(PATH.read_text(encoding="utf8").replace(old, new), encoding="utf8")
    with pytest.raises(ValueError):
        load_catalog(path)


def test_quality():
    a = Result(
        provider="OpenAI",
        model=BASE.model,
        revision=BASE.revision,
        task="Math",
        source="test",
        scorer="exact",
        workload_sha256="a" * 64,
        conditions="API",
        collected="2026-05-01",
        prompts=20,
        scheduled=20,
        issued=20,
        succeeded=20,
        scored=20,
        correct=17,
        median_ms=None,
        usd_per_1000=None,
        price_version=None,
    )
    b = replace(a, model=MINI.model, revision=MINI.revision, correct=15)
    release = Release("example", "2026-05-03", (a, b))
    assert quality_pairs(release, BASE, MINI) == {"Math": (a, b)}
    for changes in (dict(conditions="other"), dict(scored=19), dict(workload_sha256="b" * 64)):
        newer = replace(b, collected="2026-05-02", **changes)
        assert not quality_pairs(replace(release, rows=(a, b, newer)), BASE, MINI)
    assert not quality_pairs(release, BASE, PLUS)
    assert not quality_pairs(release, replace(BASE, revision="other"), MINI)
    assert not quality_pairs(None, BASE, MINI)


def test_cost_planner():
    app = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30)
    app.session_state["section"] = "Budget planner"
    app.run()
    app.toggle[0].set_value(True).run()
    assert not app.exception
    assert [m.value for m in app.metric[-2:]] == ["$187.50", "$56.25"]
    assert any("70.0%" in t.value for t in app.text)
    assert any("No fully scored" in c.value for c in app.caption)
    app.number_input[-1].set_value(80.0).run()
    assert app.table[0].value[BASE.sku].iloc[3] == "₹15,000.00"
    app.selectbox[1].select(PLUS.sku).run()
    assert not app.exception
    assert any("more per month" in t.value for t in app.text)
    app.number_input[1].set_value(500).run()
    assert app.metric[-1].value == "$187.50"
