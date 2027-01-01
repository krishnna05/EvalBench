"""Read only independently reviewed, public historical records."""

import math
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from evalbench.services import overview
from evalbench.services.overview import Release
from evalbench.services.publication import approval, check_fields, read_pinned

APPROVED_SHA256: str | None = None
TEXT_FIELDS = ("prompt", "reference", "response")
ENDPOINTS = ("quality", "reliability", "latency", "cost")
MEASURES = {
    "Latency (ms)": "elapsed_ms",
    "Input tokens": "input_tokens",
    "Output tokens": "output_tokens",
    "Score": "score",
    "Cost (USD)": "cost_usd",
}


@dataclass(frozen=True)
class Record:
    id: str
    summary: int
    prompt_id: str
    category: str
    repetition: int
    status: str
    score: int | None
    input_tokens: int | None
    output_tokens: int | None
    elapsed_ms: float | None
    cost_usd: float | None

    def validate(self, release):
        for label in (self.id, self.prompt_id, self.category):
            if not isinstance(label, str) or not re.fullmatch(r"[\w][\w .-]{0,79}", label):
                raise ValueError("Invalid identifier")
        if type(self.summary) is not int or not 0 <= self.summary < len(release.rows):
            raise ValueError("Unknown summary")
        result = release.rows[self.summary]
        if type(self.repetition) is not int or not 1 <= self.repetition <= result.scheduled:
            raise ValueError("Invalid repetition")
        if self.status not in ("success", "failed", "unknown", "pending"):
            raise ValueError("Invalid status")
        if self.score is not None and (type(self.score) is not int or self.score not in (0, 1)):
            raise ValueError("Invalid score")
        for value in (self.input_tokens, self.output_tokens):
            if value is not None and (type(value) is not int or not 0 <= value <= 2**31):
                raise ValueError("Invalid usage")
        for value in (self.elapsed_ms, self.cost_usd):
            if value is not None and (
                type(value) not in (float, int)
                or not math.isfinite(value)
                or not 0 <= value <= 1e12
            ):
                raise ValueError("Invalid measurement")
        if self.cost_usd is not None and not result.price_version:
            raise ValueError("Unversioned cost")
        if self.status != "success" and any(
            getattr(self, key) is not None for key in MEASURES.values()
        ):
            raise ValueError("Unexpected measurements")


@dataclass(frozen=True)
class History:
    records: tuple[Record, ...]
    texts: dict[str, dict[str, str]]
    licenses: dict[str, str]
    reviews: dict[tuple[int, int], frozenset[str]] = field(default_factory=dict)


def parse_reviews(items, release, groups):
    """Only a reviewed pair may support inference. Exchangeability is metric-specific."""
    reviews = {}
    if not isinstance(items, list) or len(items) > 1000:
        raise ValueError("Invalid comparison list")
    for item in items:
        check_fields(item, {"summaries", "independent_prompts", "exchangeable"})
        if not isinstance(item["summaries"], list):
            raise ValueError("Invalid summary pair")
        a, b = item["summaries"]
        metrics = item["exchangeable"]
        if (
            type(a) is not int
            or type(b) is not int
            or a not in groups
            or b not in groups
            or release.rows[a].identity == release.rows[b].identity
            or release.rows[a].workload != release.rows[b].workload
            or item["independent_prompts"] is not True
            or not isinstance(metrics, list)
            or len(metrics) != len(set(metrics))
            or not set(metrics).issubset(ENDPOINTS)
        ):
            raise ValueError("Invalid comparison review")
        key = min(a, b), max(a, b)
        if key in reviews:
            raise ValueError("Duplicate comparison review")
        reviews[key] = frozenset(metrics)
    return reviews


def parse_history(doc, release):
    check_fields(
        doc,
        {
            "schema",
            "scope",
            "version",
            "publish_results",
            "publish_text",
            "sources",
            "records",
            "texts",
            "overview_sha256",
        },
        {"comparisons"},
    )
    if (
        doc["schema"] != "history-v1"
        or doc["scope"] != "public"
        or doc["publish_results"] is not True
        or doc["version"] != release.version
        or not isinstance(doc["sources"], dict)
        or not isinstance(doc["records"], list)
        or not 1 <= len(doc["records"]) <= 5000
    ):
        raise ValueError("Unapproved history")
    records = tuple(Record(**item) for item in doc["records"])
    by_id = {}
    groups = defaultdict(list)
    seen = set()
    licenses = {}
    for row in records:
        row.validate(release)
        source = release.rows[row.summary].source
        if source not in licenses:
            policy = approval(source)
            rights = doc["sources"].get(source)
            check_fields(rights, {"license", "publish_results", "text_fields"})
            license_name = rights["license"]
            fields = rights["text_fields"]
            if (
                rights["publish_results"] is not True
                or not isinstance(license_name, str)
                or not license_name.strip()
                or len(license_name) > 300
                or not license_name.isprintable()
                or license_name != policy.history_license
                or not isinstance(fields, list)
                or len(fields) != len(set(fields))
                or not set(fields).issubset(TEXT_FIELDS)
                or not set(fields).issubset(policy.text_fields)
                or (fields and doc["publish_text"] is not True)
            ):
                raise ValueError("Source approval missing")
            licenses[source] = license_name
        key = row.summary, row.prompt_id, row.repetition
        if key in seen or row.id in by_id:
            raise ValueError("Duplicate record")
        seen.add(key)
        by_id[row.id] = row
        groups[row.summary].append(row)

    if licenses.keys() != doc["sources"].keys():
        raise ValueError("Unused source declaration")

    # A public selection can be smaller than its source run, but cannot exceed it.
    for index, rows in groups.items():
        result = release.rows[index]
        scored = [r.score for r in rows if r.score is not None]
        successes = sum(r.status == "success" for r in rows)
        if (
            len(rows) > result.scheduled
            or len({r.prompt_id for r in rows}) > result.prompts
            or successes > result.succeeded
            or sum(r.status == "failed" for r in rows) > result.issued - result.succeeded
            or len(rows) - successes > result.scheduled - result.succeeded
            or sum(scored) > result.correct
            or scored.count(0) > result.scored - result.correct
            or successes - len(scored) > result.succeeded - result.scored
        ):
            raise ValueError("Selection conflicts with summary")

    texts = doc["texts"]
    if not isinstance(texts, dict) or type(doc["publish_text"]) is not bool:
        raise ValueError("Missing publication policy")
    for key, fields in texts.items():
        row = by_id[key]
        allowed = doc["sources"][release.rows[row.summary].source]["text_fields"]
        if (
            not doc["publish_text"]
            or not isinstance(fields, dict)
            or not fields
            or not set(fields).issubset(allowed)
            or ("response" in fields and row.status != "success")
        ):
            raise ValueError("Unapproved text")
        for value in fields.values():
            if not isinstance(value, str) or not value.strip() or len(value.encode()) > 16384:
                raise ValueError("Invalid text")
    return History(
        records, texts, licenses, parse_reviews(doc.get("comparisons", []), release, groups)
    )


def load_history(folder: Path, release: Release | None):
    if APPROVED_SHA256 is None or release is None:
        return None
    try:
        doc = read_pinned(folder / "history.json", APPROVED_SHA256, 4_000_000)
        if not overview.APPROVED_SHA256 or doc["overview_sha256"] != overview.APPROVED_SHA256:
            raise ValueError("Overview mismatch")
        return parse_history(doc, release)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("Could not verify historical records") from exc


def distribution(rows, field):
    values = [getattr(r, field) for r in rows if getattr(r, field) is not None]
    if not values:
        return [], None
    low, high = min(values), max(values)
    if low == high:
        bins = [(str(low), len(values))]
    elif field == "score":
        bins = [("0", values.count(0)), ("1", values.count(1))]
    else:
        n = min(12, math.ceil(math.sqrt(len(values))))
        counts = [0] * n
        for value in values:
            counts[min(n - 1, int((value - low) / (high - low) * n))] += 1
        edges = [low + (high - low) * i / n for i in range(n + 1)]
        bins = [
            (f"{i + 1:02} · {edges[i]:.5g}–{edges[i + 1]:.5g}", count)
            for i, count in enumerate(counts)
        ]
    if len(values) < 4 or field == "score":
        return bins, None
    q1, _, q3 = statistics.quantiles(values, n=4, method="inclusive")
    margin = 1.5 * (q3 - q1)
    return bins, {
        r.id
        for r in rows
        if (x := getattr(r, field)) is not None and (x < q1 - margin or x > q3 + margin)
    }


def correlation(rows, x, y):
    pairs = [
        (getattr(r, x), getattr(r, y))
        for r in rows
        if getattr(r, x) is not None and getattr(r, y) is not None
    ]
    if len(pairs) < 3 or x == y:
        return len(pairs), None
    try:
        return len(pairs), statistics.correlation(*zip(*pairs, strict=True))
    except statistics.StatisticsError:
        return len(pairs), None
