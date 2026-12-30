"""Filter comparable benchmark rows before weighting cost and quality."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import groupby

from evalbench.services.overview import Result

LATENCY = {"Interactive": "P95", "Batch": "Median"}


@dataclass(frozen=True)
class Preferences:
    budget: int
    requests: int
    use_case: str
    max_ms: int
    quality_floor: int
    reliability_floor: int
    quality_weight: int

    def __post_init__(self):
        for value, low, high in (
            (self.budget, 0, 10_000_000),
            (self.requests, 1, 3_100_000_000),
            (self.max_ms, 1, 86_400_000),
            (self.quality_floor, 0, 100),
            (self.reliability_floor, 0, 100),
            (self.quality_weight, 0, 100),
        ):
            if type(value) is not int or not low <= value <= high:
                raise ValueError("Invalid workload or preference")
        if self.use_case not in LATENCY:
            raise ValueError("Unknown use case")

    def latency(self, row):
        return row.p95_ms if self.use_case == "Interactive" else row.median_ms


@dataclass(frozen=True)
class Choice:
    row: Result
    monthly: Decimal
    quality: Fraction
    score: Fraction


@dataclass
class Recommendations:
    ranked: list[Choice]
    frontier: set[tuple[str, str, str]]
    excluded: list[tuple[Result, list[str]]]


def frontier(choices):
    """Keep all identities tied at a nondominated cost and quality point."""
    best = None
    ids = set()
    ordered = sorted(choices, key=lambda c: c.monthly)
    for _, group in groupby(ordered, key=lambda c: c.monthly):
        same_cost = list(group)
        highest = max(c.quality for c in same_cost)
        if best is None or highest > best:
            ids.update(c.row.identity for c in same_cost if c.quality == highest)
            best = highest
    return ids


def recommend(rows: list[Result], prefs: Preferences, price_version: str | None):
    if len({row.workload for row in rows}) > 1 or len({r.identity for r in rows}) != len(rows):
        raise ValueError("Select one matched workload with distinct model versions")
    choices = []
    excluded = []
    weight = Fraction(prefs.quality_weight, 100)
    for row in rows:
        reasons = []
        if row.usd_per_1000 is None or not row.price_version:
            reasons.append("No verified cost")
        elif row.price_version != price_version:
            reasons.append("Different price version")
        else:
            monthly = Decimal(str(row.usd_per_1000)) * prefs.requests / 1000
            if monthly > prefs.budget:
                reasons.append(f"Monthly USD {monthly:,.6f} exceeds {prefs.budget:,}")
        if row.issued != row.scheduled or row.reliability is None:
            reasons.append("Incomplete request outcomes")
        elif row.succeeded * 100 < prefs.reliability_floor * row.issued:
            reasons.append(
                f"Reliability {row.reliability:.2%} below {prefs.reliability_floor}%"
            )
        if not row.scored or row.scored != row.succeeded:
            reasons.append(
                "Missing scores for successful requests"
                if row.succeeded
                else "No successful requests to score"
            )
        elif row.correct * 100 < prefs.quality_floor * row.scored:
            reasons.append(f"Quality {row.quality:.2%} below {prefs.quality_floor}%")
        latency = prefs.latency(row)
        label = LATENCY[prefs.use_case]
        if latency is None:
            reasons.append(f"No {label.lower()} latency")
        elif latency > prefs.max_ms:
            reasons.append(f"{label} {latency:g} ms exceeds {prefs.max_ms:,} ms")
        if reasons:
            excluded.append((row, reasons))
            continue
        quality = Fraction(row.correct, row.scored)
        remaining = 1 - Fraction(monthly) / prefs.budget if prefs.budget else Fraction(1)
        score = weight * quality + (1 - weight) * remaining
        choices.append(Choice(row, monthly, quality, score))
    choices.sort(key=lambda c: (-c.score, -c.quality, c.monthly, c.row.identity))
    return Recommendations(choices, frontier(choices), excluded)
