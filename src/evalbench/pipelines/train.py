"""Run or reproduce a local experiment. No models are served or published."""

import argparse
import hashlib
import json
import platform
import sqlite3
from pathlib import Path

import numpy as np

from evalbench.pipelines.features import FEATURES, TARGETS, partition, private, synthetic
from evalbench.pipelines.prompts import ID

MIN_PROMPTS = {"train": 60, "validation": 20, "test": 20, "temporal": 20}
DEPTHS = (2, 4)
TREES = 32


def candidates(classification, seed):
    from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
    from xgboost import XGBClassifier, XGBRegressor

    forest = RandomForestClassifier if classification else RandomForestRegressor
    boost = XGBClassifier if classification else XGBRegressor
    for depth in DEPTHS:
        opts = dict(random_state=seed, n_jobs=1, n_estimators=TREES, max_depth=depth)
        yield f"forest-{depth}", forest(min_samples_leaf=3, **opts)
        yield f"xgboost-{depth}", boost(tree_method="hist", learning_rate=0.1, **opts)


def sample(rows, target):
    usable = [r for r in rows if getattr(r, target) is not None]
    x = np.array([r.x for r in usable], dtype=float)
    y = np.array([getattr(r, target) for r in usable], dtype=float)
    if not np.isfinite(y).all() or (y < 0).any():
        raise ValueError("Invalid training target")
    counts = dict(
        rows=len(usable),
        excluded=len(rows) - len(usable),
        prompts=len({r.prompt_id for r in usable}),
        families=len({r.family for r in usable}),
    )
    if target == "failure":
        if not np.isin(y, [0, 1]).all():
            raise ValueError("Invalid failure outcome")
        counts["class_prompts"] = [
            len({r.prompt_id for r in usable if r.failure == label}) for label in (0, 1)
        ]
    return x, y, counts


def supported(split, counts):
    return (
        counts["prompts"] >= MIN_PROMPTS[split]
        and counts["families"] >= 3
        and min(counts.get("class_prompts", [5])) >= 5
    )


def metrics(y, predicted, classification):
    p = np.asarray(predicted, dtype=float)
    if not np.isfinite(p).all():
        raise ValueError("Nonfinite prediction")
    if not classification:
        return {"mae": float(np.abs(y - p).mean())}
    if (p < 0).any() or (p > 1).any():
        raise ValueError("Invalid probability")
    bins = []
    indices = np.minimum((p * 5).astype(int), 4)
    for i in range(5):
        mask = indices == i
        if mask.any():
            bins.append(
                dict(
                    bin=i,
                    count=int(mask.sum()),
                    predicted=float(p[mask].mean()),
                    observed=float(y[mask].mean()),
                )
            )
    return dict(brier=float(np.square(y - p).mean()), calibration=bins)


def experiment(groups, target, seed):
    classification = target == "failure"
    loss = "brier" if classification else "mae"
    samples = {k: sample(v, target) for k, v in groups.items()}
    report = dict(
        loss=loss, counts={k: v[2] for k, v in samples.items()}, status="insufficient"
    )
    train_x, train_y, _ = samples["train"]
    if any(not supported(k, samples[k][2]) for k in ("train", "validation")) or (
        np.unique(train_y).size < 2
    ):
        return report
    constant = float(train_y.mean() if classification else np.median(train_y))
    report.update(baseline="prevalence" if classification else "median", constant=constant)

    def evaluate(model, split):
        x, y, _ = samples[split]
        if model is None:
            predictions = np.full(len(y), constant)
        elif classification:
            predictions = model.predict_proba(x)[:, 1]
        else:
            predictions = np.maximum(0, model.predict(x))
        return metrics(y, predictions, classification)

    validation = {"baseline": evaluate(None, "validation")}
    best = None
    selected = "baseline"
    for name, model in candidates(classification, seed):
        model.fit(train_x, train_y)
        validation[name] = evaluate(model, "validation")
        if validation[name][loss] < validation[selected][loss]:
            best, selected = model, name
    report.update(validation=validation, selected=selected)
    for split in ("test", "temporal"):
        if split in samples and supported(split, samples[split][2]):
            report[split] = {
                "baseline": evaluate(None, split),
                "selected": evaluate(best, split),
            }
    if "test" in report:
        beats = all(
            split in report
            and report[split]["selected"][loss] < report[split]["baseline"][loss]
            for split in ("test", "temporal")
            if split in samples
        )
        report["status"] = "research_only" if beats else "withheld"
    return report


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def results(rows, provenance, seed):
    import scipy
    import sklearn
    import xgboost
    from threadpoolctl import threadpool_limits

    groups = partition(rows)
    splits = {}
    for name, group in groups.items():
        keys = sorted((r.family, r.prompt_id) for r in group)
        splits[name] = dict(
            rows=len(keys), membership_sha256=hashlib.sha256(encode(keys)).hexdigest()
        )
    environment = dict(
        python=platform.python_version(),
        platform=platform.system(),
        architecture=platform.machine(),
        numpy=np.__version__,
        scipy=scipy.__version__,
        sklearn=sklearn.__version__,
        xgboost=xgboost.__version__,
    )
    with threadpool_limits(limits=1):
        targets = {name: experiment(groups, name, seed) for name in TARGETS}
    return dict(
        schema="training-v1",
        publish=False,
        environment=environment,
        source=provenance,
        seed=seed,
        features=FEATURES,
        splits=splits,
        minimum_prompts=MIN_PROMPTS,
        grid=dict(
            depths=DEPTHS, trees=TREES, forest_min_leaf=3, xgb_learning_rate=0.1, threads=1
        ),
        targets=targets,
    )


def run(
    root: Path,
    name: str,
    seed=42,
    *,
    fixture=False,
    version=None,
    run_id=None,
    later=None,
    verify=False,
):
    if not ID.fullmatch(name) or not 0 <= seed < 2**31:
        raise ValueError("Invalid experiment ID or seed")
    path = root / "mlruns" / f"{name}.json"
    if verify and not path.is_file():
        raise ValueError("Missing experiment report")
    if not verify and path.exists():
        raise ValueError("Report already exists. Choose a new name or use --verify")
    if fixture:
        if version or run_id or later:
            raise ValueError("Synthetic mode cannot include real runs")
        rows, source = synthetic()
    else:
        if not version or not run_id:
            raise ValueError("Specify --version and --run or use --fixture")
        rows, source = private(root, version, run_id, later)
    report = encode(results(rows, source, seed))
    if verify:
        if path.read_bytes() != report:
            raise ValueError("Experiment differs from saved report")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(report)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--name", required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument("--version")
    parser.add_argument("--run", dest="run_id")
    parser.add_argument("--later")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    try:
        path = run(**vars(args))
    except (OSError, KeyError, ValueError, TypeError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print("Verified" if args.verify else "Saved", path.name, "(offline research only)")


if __name__ == "__main__":
    main()
