"""Dated standard text rates and same-workload planning scenarios."""

import re
import tomllib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from evalbench.services.overview import Release

MAX_INPUT = 272_000
MAX_OUTPUT = 128_000
UNIT = 1_000_000
PRICING_URL = "https://developers.openai.com/api/docs/pricing"


@dataclass(frozen=True)
class Rate:
    model: str
    revision: str
    effective: date
    input_rate: Decimal
    output_rate: Decimal
    source: str

    @property
    def sku(self):
        return f"{self.model}-{self.revision}"

    @property
    def identity(self):
        return "OpenAI", self.model, self.revision


@dataclass(frozen=True)
class Catalog:
    version: str
    reviewed: date
    rates: dict[str, Rate]


def parse_rate(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,8})?", value):
        raise ValueError("Missing or invalid rate")
    return Decimal(value)


def load_catalog(path: Path) -> Catalog:
    try:
        with path.open("rb") as stream:
            data = tomllib.load(stream)
        reviewed = data["reviewed"]
        if (
            type(reviewed) is not date
            or reviewed > date.today()
            or data["version"] != f"openai-standard-{reviewed}"
            or data["provider"] != "OpenAI"
            or data["tier"] != "standard"
            or data["currency"] != "USD"
            or data["unit"] != UNIT
            or data["pricing_url"] != PRICING_URL
            or not 2 <= len(data["models"]) <= 50
        ):
            raise ValueError("Unsupported price catalog")
        rates = {}
        for item in data["models"]:
            rate = Rate(
                item["model"],
                item["revision"],
                item["effective"],
                parse_rate(item["input_rate"]),
                parse_rate(item["output_rate"]),
                item["source"],
            )
            revision = date.fromisoformat(rate.revision)
            if (
                not re.fullmatch(r"gpt-[a-z0-9.-]+", rate.model)
                or revision.isoformat() != rate.revision
                or type(rate.effective) is not date
                or not revision <= rate.effective <= reviewed
                or not re.fullmatch(r"https://openai\.com/index/[a-z0-9-]+/", rate.source)
                or rate.sku in rates
            ):
                raise ValueError("Ambiguous or unsupported rate")
            rates[rate.sku] = rate
        return Catalog(data["version"], reviewed, rates)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("Standard price comparison is unavailable") from exc


@dataclass(frozen=True)
class Scenario:
    inputs: int
    outputs: int
    daily: int
    days: int

    def __post_init__(self):
        for n, low, high in (
            (self.inputs, 1, MAX_INPUT),
            (self.outputs, 0, MAX_OUTPUT),
            (self.daily, 1, 100_000_000),
            (self.days, 1, 31),
        ):
            if type(n) is not int or not low <= n <= high:
                raise ValueError("Outside supported workload limits")

    def estimate(self, rate: Rate):
        request = (self.inputs * rate.input_rate + self.outputs * rate.output_rate) / UNIT
        daily = request * self.daily
        return Estimate(request, daily, daily * self.days)


@dataclass(frozen=True)
class Estimate:
    request: Decimal
    daily: Decimal
    monthly: Decimal

    @property
    def annual(self):
        return self.monthly * 12

    def amounts(self, inr_per_usd: Decimal | None = None):
        factor = Decimal(1) if inr_per_usd is None else inr_per_usd
        if not factor.is_finite() or not 0 < factor <= 100_000:
            raise ValueError("Invalid conversion rate")
        return {
            k: v * factor
            for k, v in (
                ("Per request", self.request),
                ("Per 1,000", self.request * 1000),
                ("Daily", self.daily),
                ("Monthly", self.monthly),
                ("Annual", self.annual),
            )
        }


def savings(scenario: Scenario, base: Rate, alternative: Rate):
    monthly = scenario.estimate(base).monthly
    saved = monthly - scenario.estimate(alternative).monthly
    return saved, saved / monthly if monthly else None


def quality_pairs(release: Release | None, base: Rate, alternative: Rate):
    """Only the latest fully scored, matching version of each task can support a delta."""
    if release is None:
        return {}
    pairs = {}
    latest = {}
    for row in sorted(release.rows, key=lambda item: item.collected):
        if row.identity in (base.identity, alternative.identity):
            latest.setdefault(row.task, {})[row.identity] = row
    for task, results in sorted(latest.items()):
        if len(results) != 2:
            continue
        left, right = results[base.identity], results[alternative.identity]
        if (
            left.workload == right.workload
            and left.scored == left.scheduled
            and right.scored == right.scheduled
        ):
            pairs[task] = (left, right)
    return pairs
