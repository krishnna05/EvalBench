from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


def test_public_preview():
    app = AppTest.from_file(str(APP), default_timeout=20).run()
    assert not app.exception
    assert app.title[0].value == "EvalBench"
    assert [tab.label for tab in app.tabs] == ["Budget planner", "Benchmarks", "Methodology"]
    assert "No validated benchmark" in app.info[0].value
    assert app.metric[0].value == "30,000"


def test_budget_inputs():
    app = AppTest.from_file(str(APP), default_timeout=20).run()
    for field, value in zip(app.number_input, [60, 500, 20], strict=True):
        field.set_value(value)
    app.run()
    assert not app.exception
    assert [item.value for item in app.metric] == ["10,000", "$0.006000", "$6.0000"]
