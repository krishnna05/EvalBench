"""Reproduce an experiment and stage numeric prediction trees for offline review."""

import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from evalbench.pipelines import features, train
from evalbench.pipelines.prompts import ID, TASKS
from evalbench.services.prediction import (
    FEATURES,
    IMPORTANCE,
    MAX_SIZE,
    evaluate,
    validate_model,
)


def forest_node(tree, i, classification):
    if tree.children_left[i] == -1:
        values = tree.value[i, 0]
        return float(values[1] / values.sum() if classification else values[0])
    # All six inputs are integers. Translate sklearn's <= into strict <.
    return [
        int(tree.feature[i]),
        math.floor(tree.threshold[i]) + 1,
        forest_node(tree, tree.children_left[i], classification),
        forest_node(tree, tree.children_right[i], classification),
    ]


def boost_node(node):
    if "leaf" in node:
        return node["leaf"]
    children = {c["nodeid"]: c for c in node["children"]}
    return [
        int(node["split"][1:]),
        node["split_condition"],
        boost_node(children[node["yes"]]),
        boost_node(children[node["no"]]),
    ]


def convert(estimator, target):
    if hasattr(estimator, "estimators_"):
        trees = [forest_node(t.tree_, 0, target == "failure") for t in estimator.estimators_]
        return dict(kind="forest", bias=0, trees=trees)
    booster = estimator.get_booster()
    trees = [boost_node(json.loads(t)) for t in booster.get_dump(dump_format="json")]
    params = json.loads(booster.save_config())["learner"]["learner_model_param"]
    bias = float(params["base_score"])
    if target == "failure":
        bias = math.log(bias / (1 - bias))
    return dict(kind="boost", bias=bias, trees=trees)


def predictions(estimator, x, target):
    if target == "failure":
        return estimator.predict_proba(x)[:, 1]
    return np.maximum(0, estimator.predict(x))


def importance(estimator, target, x, y, seed):
    """Shuffle the task indicators together to keep one-hot rows valid."""

    def loss(matrix):
        residual = predictions(estimator, matrix, target) - y
        return np.mean(residual**2 if target == "failure" else abs(residual))

    rng = np.random.default_rng(seed)
    original = loss(x)
    result = {}
    for i, name in enumerate(IMPORTANCE):
        changed = x.copy()
        cols = slice(i, i + 1) if i < 3 else slice(3, None)
        losses = []
        for _ in range(5):
            changed[:, cols] = x[rng.permutation(len(x)), cols]
            losses.append(loss(changed))
        result[name] = float(np.mean(losses) - original)
    return result


def build_model(groups, target, report, seed):
    if report["status"] != "research_only":
        return None
    estimator = next(
        model
        for name, model in train.candidates(target == "failure", seed)
        if name == report["selected"]
    )
    x, y, _ = train.sample(groups["train"], target)
    estimator.fit(x, y)
    model = convert(estimator, target)
    bounds = {}
    for i, task in enumerate(TASKS):
        subset = x[x[:, i + 3] == 1, :3]
        if len(subset):
            bounds[task] = [[int(col.min()), int(col.max())] for col in subset.T]
    test, observed, counts = train.sample(groups["test"], target)
    loss = report["loss"]
    model.update(
        bounds=bounds,
        prompts=counts["prompts"],
        loss=report["test"]["selected"][loss],
        baseline=report["test"]["baseline"][loss],
        importance=importance(estimator, target, test, observed, seed),
    )
    validate_model(model, target)
    for group in groups.values():
        matrix = np.asarray([r.x for r in group])
        portable = [evaluate(model, row, target) for row in matrix]
        if not np.allclose(
            portable, predictions(estimator, matrix, target), rtol=1e-5, atol=1e-5
        ):
            raise ValueError("Portable prediction mismatch")
    return model


def stage(root, name):
    from threadpoolctl import threadpool_limits

    if not ID.fullmatch(name):
        raise ValueError("Invalid experiment name")
    folder = root / "mlruns"
    raw = (folder / f"{name}.json").read_bytes()
    report = json.loads(raw)
    source = report["source"]
    if source["scope"] == "synthetic":
        rows, provenance = features.synthetic()
        identity = ["fixture", "exercise", "v2"]
        conditions = "synthetic"
    elif source["scope"] == "private":
        rows, provenance = features.private(
            root, source["version"], source["run"], source["later"]
        )
        path = root / "data/processed/snapshots" / source["version"] / "manifest.json"
        config = json.loads(path.read_bytes())["runs"][source["run"]]["config"]
        identity = [config[key] for key in ("provider", "model", "revision")]
        conditions = config["conditions"]
    else:
        raise ValueError("Unknown experiment scope")
    seed = report["seed"]
    if train.encode(train.results(rows, provenance, seed)) != raw:
        raise ValueError("Experiment did not reproduce")
    groups = features.partition(rows)
    models = {}
    with threadpool_limits(limits=1):
        for target, metrics in report["targets"].items():
            model = build_model(groups, target, metrics, seed)
            if model:
                models[target] = model
    if not models:
        raise ValueError("No eligible targets")
    bundle = dict(
        schema="predictor-v1",
        scope="review",
        publish=False,
        release=None,
        identity=identity,
        source=source.get("source", "synthetic"),
        source_scope=source["scope"],
        conditions=conditions,
        features=FEATURES,
        report_sha256=hashlib.sha256(raw).hexdigest(),
        models=models,
    )
    encoded = train.encode(bundle)
    if len(encoded) > MAX_SIZE:
        raise ValueError("Bundle exceeds size limit")
    path = folder / f"{name}.trees.json"
    with path.open("xb") as handle:
        handle.write(encoded)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    try:
        path = stage(args.root, args.name)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    print("Staged", path.name, "for local review only")


if __name__ == "__main__":
    main()
