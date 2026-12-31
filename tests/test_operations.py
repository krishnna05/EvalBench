import json
import socket
from datetime import date
from pathlib import Path
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from evalbench import __version__
from evalbench.services import operations, overview

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


@pytest.mark.parametrize(
    ("error", "status"),
    [(ValueError, "verification_failed"), (OSError, "io_error")],
)
def test_redacted_log(monkeypatch, error, status):
    log = Mock()
    monkeypatch.setattr(operations.logger, "log", log)
    loader = Mock(side_effect=error("/private/file secret-token"))
    assert operations.checked("overview", loader, "visitor-input") == (None, True)
    record = log.call_args.args[1]
    assert all(s not in record for s in ("private", "secret-token", "visitor-input"))
    data = json.loads(record)
    assert data["status"] == status and data["component"] == "overview"
    assert data["elapsed_ms"] >= 0 and data["app_version"] == __version__
    with pytest.raises(ValueError):
        operations.checked("visitor-input", loader)
    log.assert_called_once()


def test_freshness():
    today = date(2026, 1, 2)
    assert operations.age_label("2025-12-31", today) == "2 days ago"
    assert operations.age_label("2026-01-01", today) == "1 day ago"
    assert operations.age_label(today, today) == "today (UTC)"
    assert "future" in operations.age_label("2026-01-03", today)


def test_retry_preserves_scenario(monkeypatch):
    loader = Mock(side_effect=[None, OSError("private path"), None])
    monkeypatch.setattr(overview, "load_release", loader)
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    app.number_input[0].set_value(60).run()
    assert app.error and not app.exception
    assert all("private path" not in w.value for w in app.warning)
    next(b for b in app.button if b.label == "Retry verification").click().run()
    assert not app.error and not app.exception
    assert app.number_input[0].value == 60
    assert loader.call_count == 3


def test_offline_without_services(monkeypatch):
    monkeypatch.setenv("EVALBENCH_LIVE", "private-value")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(overview, "load_release", lambda path: None)
    connect = socket.socket.connect

    def offline(sock, address):
        # Windows asyncio builds its internal socket pair over ephemeral loopback TCP.
        if isinstance(address, tuple) and address[0] == "127.0.0.1" and address[1] >= 49152:
            return connect(sock, address)
        raise AssertionError("network")

    monkeypatch.setattr(socket.socket, "connect", offline)
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert any("remains disabled" in w.value for w in app.warning)
    assert all("private-value" not in w.value for w in app.warning)
    app.toggle[0].set_value(True).run()
    assert not app.exception and len(app.metric) > 3
    for section in ("Explorer", "Statistical lab", "Predictions"):
        app.session_state["section"] = section
        app.run()
        assert not app.exception and not app.error
