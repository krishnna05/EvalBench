"""Validate an offline collection and score it without changing the run database."""

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import fields
from datetime import datetime, timedelta

from evalbench.pipelines.prompts import load_prompts, structured_answer
from evalbench.pipelines.providers import MAX_BYTES
from evalbench.pipelines.runner import Plan, run_config

SCORER = "pilot-exact-v1"
SCORER_V2 = "exact-json-v2"
RETRYABLE = {
    "timeout",
    "transport",
    "http_408",
    "http_429",
    "http_500",
    "http_502",
    "http_503",
    "http_504",
}
OUTCOMES = RETRYABLE | {
    "success",
    "interrupted",
    "oversized",
    "incomplete",
    "truncated",
    "empty",
    "invalid_counts",
    "over_limit",
    "invalid_response",
}


def score(task: str, reference: str, response: str) -> int:
    answer = response.strip()
    if task == "arithmetic":
        if not re.fullmatch(r"[+-]?[0-9]+", answer):
            return 0

        # Canonicalize as strings so even long model outputs need no integer conversion.
        def canonical(value):
            digits = value.lstrip("+-").lstrip("0")
            return ("-" if digits and value.startswith("-") else "") + digits

        return int(canonical(answer) == canonical(reference))
    if task == "classification":
        return int(answer.casefold() == reference.casefold())
    if task == "extraction":
        return int(answer == reference)
    if task == "structured":
        expected = structured_answer(reference)
        try:
            actual = structured_answer(answer)
        except (ValueError, RecursionError):
            return 0
        # Python treats True and 1 as equal. JSON types must match too.
        return int(
            actual == expected and all(type(actual[k]) is type(v) for k, v in expected.items())
        )
    raise ValueError("Unknown scoring task")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_time(value):
    require(datetime.fromisoformat(value).utcoffset() == timedelta(0), "Expected UTC time")


def read_attempts(db, plan, scheduled):
    history = defaultdict(list)
    query = "SELECT id,number,started_utc,outcome,elapsed_ms FROM attempts ORDER BY id,number"
    for index, (key, number, started, outcome, elapsed) in enumerate(db.execute(query), 1):
        require(index <= plan.quota and key in scheduled, "Unexpected attempt")
        previous = history[key]
        require(
            number == len(previous) + 1 and number <= plan.retries + 1, "Invalid attempt number"
        )
        require(not previous or previous[-1]["outcome"] in RETRYABLE, "Invalid retry")
        check_time(started)
        require(
            outcome in OUTCOMES or re.fullmatch(r"http_[1-5][0-9]{2}", outcome),
            "Invalid or unresolved attempt. Resume interrupted runs first",
        )
        if outcome == "interrupted":
            require(elapsed is None, "Interrupted attempt has timing")
        else:
            require(
                isinstance(elapsed, (int, float)) and math.isfinite(elapsed) and elapsed >= 0,
                "Invalid elapsed time",
            )
        previous.append(
            dict(
                id=key, number=number, started_utc=started, outcome=outcome, elapsed_ms=elapsed
            )
        )
    return history


def validate_result(row, attempts, plan):
    last = attempts[-1] if attempts else None
    outcome = last["outcome"] if last else None
    if not last or (outcome in RETRYABLE and len(attempts) <= plan.retries):
        status = "pending"
    elif outcome == "interrupted":
        status = "unknown"
    else:
        status = "success" if outcome == "success" else "failed"
    error = outcome if status in {"unknown", "failed"} else None
    elapsed = last["elapsed_ms"] if status in {"success", "failed"} else None
    require(
        (row["status"], row["error"], row["elapsed_ms"]) == (status, error, elapsed),
        "Observation conflicts with attempt history",
    )
    for field, limit in (("input_tokens", 2**31), ("output_tokens", plan.tokens)):
        n = row[field]
        if n is not None:
            require(
                status == "success" and type(n) is int and 0 <= n <= limit,
                "Invalid token count",
            )


def evaluate(root, db):
    ((created, raw),) = db.execute("SELECT created_utc,config FROM manifest")
    check_time(created)
    config = json.loads(raw)
    plan = Plan(**{field.name: config[field.name] for field in fields(Plan)})
    prompts = load_prompts(root, plan.source)
    scorer = SCORER_V2 if any(p["task"] == "structured" for p in prompts) else SCORER
    require(raw == run_config(plan, prompts), "Run manifest differs from reviewed inputs")
    scheduled = {
        f"{p['prompt_id']}/{rep}": (p, rep)
        for p in prompts
        for rep in range(1, plan.repeats + 1)
    }
    history = read_attempts(db, plan, scheduled)
    responses = {}
    for key, text in db.execute("SELECT id,text FROM responses"):
        require(
            key in scheduled
            and key not in responses
            and isinstance(text, str)
            and text.strip()
            and len(text.encode()) <= MAX_BYTES,
            "Invalid response",
        )
        responses[key] = text

    observations = []
    query = db.execute("""SELECT id,prompt_id,task,split,repetition,status,error,
                          input_tokens,output_tokens,elapsed_ms
                          FROM observations ORDER BY id""")
    columns = [col[0] for col in query.description]
    for values in query:
        row = dict(zip(columns, values, strict=True))
        key = row["id"]
        require(key in scheduled, "Duplicate or unexpected observation")
        prompt, rep = scheduled.pop(key)
        require(
            row["repetition"] == rep
            and all(row[k] == prompt[k] for k in ("prompt_id", "task", "split")),
            "Observation differs from schedule",
        )
        validate_result(row, history.get(key, []), plan)
        row.update(family_id=prompt["family_id"], score=None, scorer_version=None)
        if row["status"] == "success":
            require(key in responses, "Missing response")
            row.update(
                score=score(row["task"], prompt["reference"], responses.pop(key)),
                scorer_version=scorer,
            )
        observations.append(row)
    require(not scheduled and not responses, "Incomplete schedule or unpaired response")
    metadata = dict(
        created_utc=created,
        config=config,
        collection_commit=None,
        statuses=dict(Counter(r["status"] for r in observations)),
        splits=dict(Counter(r["split"] for r in observations)),
    )
    return metadata, observations, [a for group in history.values() for a in group]
