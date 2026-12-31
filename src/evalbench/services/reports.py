"""Deterministic, bounded reports for the public dashboard."""

import json
from dataclasses import asdict
from datetime import date
from decimal import Decimal

from evalbench import __version__
from evalbench.services import overview, pricing

METHOD = "methods-v1"
MAX_BYTES = 2_000_000
REPLAY = (
    "Use the matching EvalBench checkout and METHODOLOGY.md. "
    "Reapply filters before comparing unrounded values."
)


def encode_value(value):
    if isinstance(value, Decimal) and value.is_finite():
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError("Unsupported report field")


def report(kind, filters, results, *, release=None, sources=None, limits):
    provenance = {"app_version": __version__, "method": METHOD, **(sources or {})}
    if release:
        provenance.update(
            release=release.version,
            published=release.published,
            overview_sha256=overview.APPROVED_SHA256,
        )
    data = dict(
        schema="evalbench-report-v1",
        kind=kind,
        provenance=provenance,
        filters=filters,
        results=results,
        limitations=limits,
        replay=REPLAY,
    )
    raw = json.dumps(
        data,
        indent=2,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        default=encode_value,
    ).encode()
    if len(raw) > MAX_BYTES:
        raise ValueError("Narrow the selection before exporting")
    return raw


def summary(row):
    return dict(
        **asdict(row),
        quality=row.quality,
        reliability=row.reliability,
        coverage=row.scored / row.scheduled,
    )


def budget_report(budget, daily, days):
    count = daily * days
    unit = Decimal(budget) / count
    return report(
        "budget",
        dict(monthly_usd=budget, requests_per_day=daily, days=days),
        dict(monthly_requests=count, usd_per_request=unit, usd_per_1000=unit * 1000),
        sources={"basis": "Visitor scenario"},
        limits="Spending ceilings only. No provider rates or measured costs.",
    )


def cost_report(budget, scenario, catalog, base, other, factor, release=None, task=None):
    saved, ratio = pricing.savings(scenario, base, other)
    rows = []
    for rate in (base, other):
        estimate = scenario.estimate(rate)
        rows.append(
            dict(
                sku=rate.sku,
                rate=asdict(rate),
                usd=estimate.amounts(),
                inr=estimate.amounts(factor) if factor is not None else None,
            )
        )
    pair = pricing.quality_pairs(release, base, other).get(task)
    return report(
        "costs",
        dict(
            **asdict(scenario),
            monthly_budget_usd=budget,
            baseline=base.sku,
            alternative=other.sku,
            inr_per_usd=factor,
            task=task,
        ),
        dict(
            estimates=rows,
            monthly_savings_usd=saved,
            annual_savings_usd=saved * 12,
            savings_fraction=ratio,
            quality=[summary(r) for r in pair] if pair else None,
        ),
        sources=dict(
            catalog=catalog.version,
            reviewed=catalog.reviewed,
            pricing_url=pricing.PRICING_URL,
            unit="USD per million tokens",
        ),
        release=release if pair else None,
        limits="Fixed standard text rates and volume. Excludes caching, tools, "
        "taxes, retries and tier adjustments. INR uses manual conversion.",
    )


def benchmark_report(release, row, prior, limit):
    return report(
        "benchmark",
        dict(task=row.task, model=row.identity, usd_limit_per_1000=limit),
        dict(
            current=summary(row),
            previous=summary(prior) if prior else None,
            quality_delta_pp=100 * (row.quality - prior.quality) if prior else None,
        ),
        release=release,
        limits="Descriptive measurements under recorded conditions. "
        "Missing values are unavailable. Changes do not establish significance.",
    )


def recommendation_report(release, group, version, prefs, result):
    sample = group[0]
    filters = dict(
        **asdict(prefs),
        task=sample.task,
        workload=sample.workload_sha256,
        price_version=version,
    )
    ranked = [
        dict(
            result=summary(c.row),
            monthly_usd=c.monthly,
            score=float(c.score),
            frontier=c.row.identity in result.frontier,
        )
        for c in result.ranked
    ]
    excluded = [dict(result=summary(row), reasons=reasons) for row, reasons in result.excluded]
    return report(
        "recommendations",
        filters,
        dict(ranked=ranked, excluded=excluded),
        release=release,
        limits="Preferences combine measured quality and unspent "
        "budget share. Workload costs and performance may change.",
    )
