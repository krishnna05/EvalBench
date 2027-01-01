"""Read-only inference for bounded numeric trees. No executable model formats."""

import math
import re
from decimal import Decimal
from pathlib import Path

from evalbench.pipelines.prompts import TASKS
from evalbench.services.pricing import MAX_INPUT, MAX_OUTPUT, UNIT
from evalbench.services.publication import approval, check_fields, read_pinned

FEATURES = ("characters", "utf8_bytes", "words", *TASKS)
TARGETS = ("elapsed_ms", "output_tokens", "failure")
IMPORTANCE = (*FEATURES[:3], "task")
APPROVED_SHA256: str | None = None
MAX_SIZE = 2_000_000


def number(x, low=0, high=1e12):
    return type(x) in (int, float) and math.isfinite(x) and low <= x <= high


def check_tree(node, lower, upper, depth=0):
    if number(node, lower, upper):
        return
    if (
        depth >= 4
        or not isinstance(node, list)
        or len(node) != 4
        or type(node[0]) is not int
        or not 0 <= node[0] < len(FEATURES)
        or not number(node[1], -1e6, 1e6)
    ):
        raise ValueError("Invalid tree node")
    check_tree(node[2], lower, upper, depth + 1)
    check_tree(node[3], lower, upper, depth + 1)


def evaluate(model, x, target):
    values = []
    for node in model["trees"]:
        while isinstance(node, list):
            node = node[2] if x[node[0]] < node[1] else node[3]
        values.append(node)
    value = math.fsum(values)
    if model["kind"] == "forest":
        value /= len(values)
    else:
        value += model["bias"]
        if target == "failure":
            value = 1 / (1 + math.exp(-max(-700, min(700, value))))
    return max(0, value)


def validate_model(model, target):
    check_fields(
        model,
        {"kind", "bias", "trees", "loss", "baseline", "prompts", "importance", "bounds"},
        {"calibration_reviewed"} if target == "failure" else {"intervals"},
    )
    if (
        model["kind"] not in ("forest", "boost")
        or not number(model["bias"], -1e12)
        or not isinstance(model["trees"], list)
        or len(model["trees"]) != 32
        or not number(model["loss"])
        or not number(model["baseline"])
        or model["loss"] >= model["baseline"]
        or type(model["prompts"]) is not int
        or not 20 <= model["prompts"] <= 1_000_000
    ):
        raise ValueError("Unsupported model or held-out result")
    forest = model["kind"] == "forest"
    if forest and model["bias"] != 0:
        raise ValueError("Unexpected forest intercept")
    if target == "failure" and model["baseline"] > 1:
        raise ValueError("Invalid Brier score")
    for tree in model["trees"]:
        check_tree(tree, 0 if forest else -1e12, 1 if forest and target == "failure" else 1e12)
    check_fields(model["importance"], set(IMPORTANCE))
    if not all(number(v, -1e12) for v in model["importance"].values()):
        raise ValueError("Invalid permutation importance")
    check_fields(model["bounds"], set(), TASKS)
    if not model["bounds"]:
        raise ValueError("Unsupported tasks")
    for bounds in model["bounds"].values():
        if not isinstance(bounds, list) or len(bounds) != 3:
            raise ValueError("Invalid bounds")
        for (low, high), limit in zip(bounds, (2048, 8192, 2048), strict=True):
            if type(low) is not int or type(high) is not int or not 1 <= low <= high <= limit:
                raise ValueError("Invalid feature range")
    intervals = model.get("intervals", {})
    check_fields(intervals, set(), model["bounds"])
    for evidence in intervals.values():
        check_fields(evidence, {"independent", "coverage", "prompts", "radius"})
        if (
            evidence["independent"] is not True
            or not number(evidence["radius"])
            or evidence["radius"] == 0
            or not number(evidence["coverage"], 0.9, 1)
            or type(evidence["prompts"]) is not int
            or evidence["prompts"] < 50
        ):
            raise ValueError("Unsupported interval")


def load_bundle(path: Path, release):
    if APPROVED_SHA256 is None or release is None:
        return None
    try:
        doc = read_pinned(path, APPROVED_SHA256, MAX_SIZE)
        check_fields(
            doc,
            {
                "schema",
                "scope",
                "publish",
                "release",
                "identity",
                "source",
                "source_scope",
                "conditions",
                "features",
                "report_sha256",
                "models",
            },
        )
        if (
            doc["schema"] != "predictor-v1"
            or doc["scope"] != "public"
            or doc["publish"] is not True
            or doc["release"] != release.version
            or doc["source_scope"] != "private"
            or not re.fullmatch("[0-9a-f]{64}", doc["report_sha256"])
            or not isinstance(doc["identity"], list)
            or doc["features"] != list(FEATURES)
            or not isinstance(doc["models"], dict)
            or not doc["models"]
            or not set(doc["models"]).issubset(TARGETS)
        ):
            raise ValueError("Invalid predictor bundle")
        supported = {
            r.task
            for r in release.rows
            if r.identity == tuple(doc["identity"])
            and r.source == doc["source"]
            and r.conditions == doc["conditions"]
        }
        if not supported or approval(doc["source"]).predictor is not True:
            raise ValueError("Unknown release scope")
        for target, model in doc["models"].items():
            validate_model(model, target)
            if not set(model["bounds"]).issubset(supported):
                raise ValueError("Unreviewed task")
            if target == "failure" and model.get("calibration_reviewed") is not True:
                raise ValueError("Unreviewed failure calibration")
        return doc
    except (
        OSError,
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise ValueError("Predictor verification failed") from exc


def predict(bundle, task, characters, byte_count, words):
    dims = characters, byte_count, words
    if (
        task not in TASKS
        or any(type(v) is not int for v in dims)
        or not 1 <= characters <= 2048
        or not characters <= byte_count <= characters * 4
        or not 1 <= words <= (characters + 1) // 2
    ):
        raise ValueError("Check character, UTF-8 byte and word counts")
    x = (*dims, *(int(t == task) for t in TASKS))
    results = {}
    for name, model in bundle["models"].items():
        bounds = model["bounds"].get(task)
        if not bounds or not all(
            lo <= n <= hi for n, (lo, hi) in zip(dims, bounds, strict=True)
        ):
            continue
        value = evaluate(model, x, name)
        limit = {"failure": 1, "output_tokens": MAX_OUTPUT, "elapsed_ms": 1e12}[name]
        if not number(value, 0, limit):
            continue
        interval = None
        evidence = model.get("intervals", {}).get(task)
        if evidence:
            radius = evidence["radius"]
            interval = max(0, value - radius), value + radius
        results[name] = (value, interval)
    return results


def derived_cost(bundle, results, catalog, inputs):
    if (
        catalog is None
        or "output_tokens" not in results
        or type(inputs) is not int
        or not 1 <= inputs <= MAX_INPUT
    ):
        return None
    rate = next(
        (r for r in catalog.rates.values() if r.identity == tuple(bundle["identity"])), None
    )
    if rate is None:
        return None
    return (
        inputs * rate.input_rate + Decimal(str(results["output_tokens"][0])) * rate.output_rate
    ) / UNIT
