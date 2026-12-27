"""Loopback-only development adapters. No proxy, redirects or credentials."""

import json
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException

PORTS = {"ollama": 11434, "local-chat": 8080}
MAX_BYTES = 65536


@dataclass(frozen=True)
class Result:
    text: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    error: str | None = None
    retryable: bool = False


def decode(provider, body, limit):
    if len(body) > MAX_BYTES:
        return Result(error="oversized")
    try:
        data = json.loads(body.decode("utf-8"))
        if provider == "ollama":
            if data["done"] is not True or data.get("error"):
                return Result(error="incomplete")
            text = data["response"]
            counts = data.get("prompt_eval_count"), data.get("eval_count")
            reason = data.get("done_reason", "stop")
        else:
            choice = data["choices"][0]
            reason = choice["finish_reason"]
            text = choice["message"]["content"]
            usage = data.get("usage") or {}
            counts = usage.get("prompt_tokens"), usage.get("completion_tokens")
        if reason != "stop":
            return Result(error="truncated" if reason == "length" else "incomplete")
        if not isinstance(text, str) or not text.strip():
            return Result(error="empty")
        text.encode("utf-8")
        if any(n is not None and (type(n) is not int or not 0 <= n <= 2**31) for n in counts):
            return Result(error="invalid_counts")
        if counts[1] is not None and counts[1] > limit:
            return Result(error="over_limit")
        return Result(text, *counts)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        return Result(error="invalid_response")


def generate(plan, prompt):
    payload = {"model": plan.model, "stream": False}
    if plan.provider == "ollama":
        path = "/api/generate"
        payload.update(prompt=prompt, options={"temperature": 0, "num_predict": plan.tokens})
    else:
        path = "/v1/chat/completions"
        payload.update(
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            max_tokens=plan.tokens,
        )
    conn = HTTPConnection("127.0.0.1", PORTS[plan.provider], timeout=plan.timeout)
    try:
        conn.request("POST", path, json.dumps(payload), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            return Result(
                error=f"http_{response.status}",
                retryable=response.status in {408, 429, 500, 502, 503, 504},
            )
        return decode(plan.provider, response.read(MAX_BYTES + 1), plan.tokens)
    except TimeoutError:
        return Result(error="timeout", retryable=True)
    except (OSError, HTTPException):
        return Result(error="transport", retryable=True)
    finally:
        conn.close()
