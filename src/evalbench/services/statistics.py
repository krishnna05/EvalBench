"""Paired effects from public records. One task and one model pair per family."""

from collections import defaultdict
from dataclasses import dataclass
from statistics import fmean

import numpy as np

from evalbench.services.history import ENDPOINTS, History
from evalbench.services.overview import Release

MIN_PROMPTS = 20
BOOTSTRAPS = 2000
PERMUTATIONS = 9999
BATCH = 64


@dataclass
class Effect:
    name: str
    prompts: int
    difference: float | None
    note: str
    interval: tuple[float, float] | None = None
    p: float | None = None
    adjusted: float | None = None


def holm(values):
    """Step down over the fixed family, counting unavailable tests conservatively."""
    adjusted = [None] * len(values)
    running = 0.0
    order = sorted((i for i, p in enumerate(values) if p is not None), key=values.__getitem__)
    for pos, index in enumerate(order):
        running = max(running, (len(values) - pos) * values[index])
        adjusted[index] = min(1.0, running)
    return adjusted


def bootstrap(diffs):
    rng = np.random.default_rng(1701)
    means = np.empty(BOOTSTRAPS)
    for start in range(0, BOOTSTRAPS, BATCH):
        target = means[start : start + BATCH]
        target[:] = rng.choice(diffs, size=(len(target), len(diffs))).mean(axis=1)
    return tuple(map(float, np.quantile(means, [0.025, 0.975])))


def sign_test(diffs):
    """Two-sided paired permutation test of the mean, exact for small supports."""
    nonzero = diffs[diffs != 0]
    observed = abs(nonzero.sum())
    n = len(nonzero)
    if observed == 0:
        return 1.0
    exact = n <= 14
    draws = 2**n if exact else PERMUTATIONS
    rng = np.random.default_rng(1702)
    hits = 0
    for start in range(0, draws, BATCH):
        stop = min(start + BATCH, draws)
        if exact:
            bits = (np.arange(start, stop)[:, None] >> np.arange(n)) & 1
        else:
            bits = rng.integers(0, 2, size=(stop - start, n), dtype=np.int8)
        totals = np.abs(((2 * bits - 1) * nonzero).sum(axis=1))
        hits += int(np.count_nonzero(totals >= observed * (1 - 1e-12)))
    return hits / draws if exact else (hits + 1) / (draws + 1)


def measure(row, name):
    if name == "reliability":
        return float(row.status == "success") if row.status in ("success", "failed") else None
    if row.status != "success":
        return None
    return {"quality": row.score, "latency": row.elapsed_ms, "cost": row.cost_usd}[name]


def estimate(name, matched, total, review):
    differences = []
    for pairs in matched:
        observed = [(measure(a, name), measure(b, name)) for a, b in pairs]
        if all(x is not None and y is not None for x, y in observed):
            differences.append(fmean(y - x for x, y in observed))
    n = len(differences)
    effect = Effect(name, n, fmean(differences) if n else None, "")
    if n != total:
        effect.note = "Incomplete paired coverage"
    elif n < MIN_PROMPTS:
        effect.note = f"Fewer than {MIN_PROMPTS} prompts"
    elif len(set(differences)) == 1:
        effect.note = "No variation in paired differences"
    elif review is None:
        effect.note = "Prompt independence unverified"
    else:
        diffs = np.asarray(differences, dtype=float)
        low, high = bootstrap(diffs)
        if low == high:
            effect.note = "Bootstrap interval collapsed"
        else:
            effect.interval = (low, high)
            if name in review:
                effect.p = sign_test(diffs)
            else:
                effect.note = "Exchangeability unverified"
    return effect


def compare(release: Release, history: History, a: int, b: int):
    if any(type(i) is not int or not 0 <= i < len(release.rows) for i in (a, b)):
        raise ValueError("Select two available results")
    left, right = release.rows[a], release.rows[b]
    if left.identity == right.identity or left.workload != right.workload:
        raise ValueError("Select different model versions with matching workloads")
    runs = {a: defaultdict(dict), b: defaultdict(dict)}
    for row in history.records:
        if row.summary not in runs:
            continue
        repeats = runs[row.summary][row.prompt_id]
        if row.repetition in repeats:
            raise ValueError("Duplicate repetition")
        repeats[row.repetition] = row
    first, second = runs[a], runs[b]
    matched = []
    for prompt in sorted(first.keys() & second.keys()):
        x, y = first[prompt], second[prompt]
        if x.keys() == y.keys() and all(x[i].category == y[i].category for i in x):
            matched.append([(x[i], y[i]) for i in sorted(x)])
    if not matched:
        raise ValueError("No prompts with matching categories and repetitions")
    review = history.reviews.get((min(a, b), max(a, b)))
    complete = sum(map(len, matched)) == left.scheduled
    if not complete:
        review = None
    effects = []
    for name in ENDPOINTS:
        if name == "cost" and (
            not left.price_version or left.price_version != right.price_version
        ):
            effects.append(Effect(name, 0, None, "No common price version"))
        else:
            effect = estimate(name, matched, left.prompts, review)
            if effect.prompts == left.prompts and not complete:
                effect.note = "Incomplete repetition coverage"
            effects.append(effect)
    for effect, adjusted in zip(effects, holm([e.p for e in effects]), strict=True):
        effect.adjusted = adjusted
    return effects
