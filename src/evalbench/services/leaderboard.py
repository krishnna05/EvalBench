"""Descriptive rankings within one reviewed workload."""

import csv
import io
import json
from dataclasses import asdict

from evalbench import __version__
from evalbench.services import overview
from evalbench.services.overview import Release, Result
from evalbench.services.reports import MAX_BYTES, METHOD

METRICS = {
    "Quality": "quality",
    "Reliability": "reliability",
    "Median latency": "median_ms",
    "P95 latency": "p95_ms",
    "Cost per 1,000": "usd_per_1000",
}


def workloads(release: Release, task: str):
    """Retain only the newest result per model version before grouping."""
    latest = {}
    for row in sorted(release.rows, key=lambda r: r.collected):
        if row.task == task:
            latest[row.identity] = row
    groups = {}
    for row in sorted(latest.values(), key=lambda r: r.identity):
        groups.setdefault(row.workload, []).append(row)
    return sorted(groups.values(), key=lambda group: (-len(group), group[0].workload))


def ranking(rows: list[Result], metric: str):
    if len({r.workload for r in rows}) > 1:
        raise ValueError("Select one workload")
    field = METRICS[metric]
    higher = field in ("quality", "reliability")
    prices = {r.price_version for r in rows if r.usd_per_1000 is not None}

    def value(row):
        if field == "quality" and row.scored != row.scheduled:
            return None
        if field == "reliability" and row.issued != row.scheduled:
            return None
        if field == "usd_per_1000" and len(prices) > 1:
            return None
        return getattr(row, field)

    def order(row):
        n = value(row)
        return n is None, (n or 0) * (-1 if higher else 1), row.identity

    result = []
    previous = None
    rank = None
    for position, row in enumerate(sorted(rows, key=order), 1):
        n = value(row)
        if n != previous:
            rank = position if n is not None else None
        result.append((rank, row))
        previous = n
    return result


def export_csv(release, metric, ranked, providers=()):
    """Include the selection, denominators, provenance and raw numeric values."""
    if not 1 <= len(ranked) <= 1000:
        raise ValueError("Invalid leaderboard size")
    output = io.StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    selection = json.dumps(sorted(providers), ensure_ascii=False)
    if len(selection.encode()) * len(ranked) > MAX_BYTES:
        raise ValueError("Narrow the selection before exporting")
    writer.writerow(
        [
            "release",
            "published",
            "app_version",
            "method",
            "overview_sha256",
            "provider_filter",
            "rank_by",
            "rank",
            "quality",
            "reliability",
            *asdict(ranked[0][1]),
        ]
    )
    for rank, row in ranked:
        values = [
            release.version,
            release.published,
            __version__,
            METHOD,
            overview.APPROVED_SHA256,
            selection,
            metric,
            rank,
            row.quality,
            row.reliability,
            *asdict(row).values(),
        ]
        writer.writerow(
            "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
            for v in values
        )
    data = output.getvalue()
    if len(data.encode()) > MAX_BYTES:
        raise ValueError("Narrow the selection before exporting")
    return data
