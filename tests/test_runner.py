import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from shutil import copyfile
from unittest.mock import Mock

import pytest

from evalbench.pipelines import providers, runner
from evalbench.pipelines.providers import Result
from evalbench.pipelines.runner import Plan, run

PLAN = Plan("example", "digest", "CPU", "warm")
DB = "data/raw/runs/test.sqlite3"


@pytest.fixture
def root(tmp_path, monkeypatch):
    for path in ("configs/sources.toml", "data/sample/pilot-v1.csv"):
        (tmp_path / path).parent.mkdir(parents=True)
        copyfile(Path(__file__).resolve().parents[1] / path, tmp_path / path)
    monkeypatch.setattr(providers, "HTTPConnection", Mock(side_effect=AssertionError))
    monkeypatch.setattr(runner, "time", Mock(monotonic=lambda: 0))
    return tmp_path


def test_preview(root):
    assert run(root, "test", replace(PLAN, repeats=2)) == {"planned": 36, "attempt_limit": 36}
    assert not (root / "data/raw").exists()
    with pytest.raises(ValueError):
        run(root, "../test", PLAN, execute=True)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"quota": 0},
        {"timeout": 301},
        {"tokens": -1},
        {"retries": 4},
        {"repeats": 11},
        {"provider": "remote"},
        {"model": "example:cloud"},
    ],
)
def test_bounds(kwargs):
    with pytest.raises(ValueError):
        replace(PLAN, **kwargs)


def test_retry_quota_and_resume(root, monkeypatch):
    plan = replace(PLAN, quota=3)
    send = Mock(
        side_effect=[
            Result(error="timeout", retryable=True),
            Result("answer", 7, 1),
            Result(error="http_400"),
        ]
    )
    monkeypatch.setattr(runner, "generate", send)
    for _ in range(2):
        assert run(root, "test", plan, execute=True) == {
            "success": 1,
            "failed": 1,
            "pending": 16,
        }
    assert send.call_count == 3
    runner.time.sleep.assert_called_once_with(1)
    with closing(sqlite3.connect(root / DB)) as db:
        config = json.loads(db.execute("SELECT config FROM manifest").fetchone()[0])
        assert config["revision"] == PLAN.revision
        assert db.execute(
            "SELECT text,input_tokens,output_tokens,score FROM responses JOIN "
            "observations USING(id)"
        ).fetchall() == [("answer", 7, 1, None)]
        assert db.execute("SELECT number FROM attempts ORDER BY rowid").fetchall() == [
            (1,),
            (2,),
            (1,),
        ]
    with pytest.raises(ValueError, match="changed"):
        run(root, "test", replace(plan, quota=4), execute=True)


def test_interruption(root, monkeypatch):
    send = Mock(side_effect=[Result("first"), KeyboardInterrupt()])
    monkeypatch.setattr(runner, "generate", send)
    with pytest.raises(KeyboardInterrupt):
        run(root, "test", PLAN, execute=True)
    send.side_effect = None
    send.return_value = Result("later")
    assert run(root, "test", PLAN, execute=True) == {"success": 17, "unknown": 1}
    assert len({call.args[1] for call in send.call_args_list}) == 18 == send.call_count


def test_retry_exhaustion(root, monkeypatch):
    send = Mock(return_value=Result(error="transport", retryable=True))
    monkeypatch.setattr(runner, "generate", send)
    assert run(root, "test", replace(PLAN, quota=2), execute=True) == {
        "failed": 1,
        "pending": 17,
    }
    assert send.call_count == 2


@pytest.mark.parametrize(
    "provider,port,path,body",
    [
        ("ollama", 11434, "/api/generate", {"done": True, "response": "answer"}),
        (
            "local-chat",
            8080,
            "/v1/chat/completions",
            {"choices": [{"message": {"content": "answer"}, "finish_reason": "stop"}]},
        ),
    ],
)
def test_local_protocol(root, provider, port, path, body):
    factory = providers.HTTPConnection
    factory.side_effect = None
    conn = factory.return_value
    response = conn.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps(body).encode()
    plan = replace(PLAN, provider=provider)
    assert providers.generate(plan, "question") == Result("answer")
    factory.assert_called_once_with("127.0.0.1", port, timeout=30)
    method, endpoint, payload, _ = conn.request.call_args.args
    assert (method, endpoint) == ("POST", path)
    assert "question" in payload and json.loads(payload)["stream"] is False
    conn.close.assert_called_once()
    for status in (302, 429, 503):
        response.status = status
        assert providers.generate(plan, "q").retryable == (status != 302)
    conn.request.side_effect = TimeoutError
    assert providers.generate(plan, "q") == Result(error="timeout", retryable=True)


@pytest.mark.parametrize(
    "body",
    [
        b"bad json",
        pytest.param(b"x" * 65537, id="oversized"),
        b'{"done":false}',
        b'{"done":true,"response":""}',
        b'{"done":true,"response":"ok","eval_count":-1}',
        b'{"done":true,"response":"ok","done_reason":"length"}',
    ],
)
def test_invalid_response(body):
    assert providers.decode("ollama", body, 64).error
