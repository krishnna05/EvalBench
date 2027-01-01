"""Public aggregate summaries. Never fall back to private snapshot directories."""

import math
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from evalbench.services.publication import approval, check_fields, read_pinned

# Pin the exact bytes in code review when a public release is approved.
APPROVED_SHA256: str | None = None


@dataclass(frozen=True)
class Result:
    provider: str
    model: str
    revision: str
    task: str
    source: str
    scorer: str
    workload_sha256: str
    conditions: str
    collected: str
    prompts: int
    scheduled: int
    issued: int
    succeeded: int
    scored: int
    correct: int
    median_ms: float | None
    usd_per_1000: float | None
    price_version: str | None
    p95_ms: float | None = None
    quality_low: float | None = None
    quality_high: float | None = None

    @property
    def workload(self):
        return (
            self.task,
            self.source,
            self.scorer,
            self.conditions,
            self.workload_sha256,
            self.prompts,
            self.scheduled,
        )

    @property
    def identity(self):
        return self.provider, self.model, self.revision

    @property
    def quality(self):
        return self.correct / self.scored if self.scored else None

    @property
    def reliability(self):
        return self.succeeded / self.issued if self.issued else None

    def validate(self, published):
        for value in (*self.identity, self.task, self.source, self.scorer, self.conditions):
            if (
                not isinstance(value, str)
                or not value.strip()
                or not value.isprintable()
                or len(value) > 160
            ):
                raise ValueError("Invalid label")
        if not re.fullmatch("[0-9a-f]{64}", self.workload_sha256):
            raise ValueError("Missing workload digest")
        day = date.fromisoformat(self.collected)
        if day.isoformat() != self.collected or day > published:
            raise ValueError("Invalid collection date")
        counts = self.correct, self.scored, self.succeeded, self.issued, self.scheduled
        if (
            any(type(n) is not int for n in (*counts, self.prompts))
            or not 1 <= self.prompts <= self.scheduled <= 1_000_000
            or min(counts) < 0
            or tuple(sorted(counts)) != counts
        ):
            raise ValueError("Inconsistent counts")
        for value in (
            self.median_ms,
            self.usd_per_1000,
            self.p95_ms,
            self.quality_low,
            self.quality_high,
        ):
            if value is not None and (
                type(value) not in (int, float) or not math.isfinite(value) or value < 0
            ):
                raise ValueError("Invalid measurement")
        if not self.succeeded and self.median_ms is not None:
            raise ValueError("Latency without successful requests")
        if self.p95_ms is not None and (self.median_ms is None or self.p95_ms < self.median_ms):
            raise ValueError("Invalid tail latency")
        if self.quality_low is not None or self.quality_high is not None:
            if (
                self.quality_low is None
                or self.quality_high is None
                or self.scored != self.scheduled
                or self.prompts < 2
                or not 0 < self.correct < self.scored
                or not self.quality_low <= self.quality <= self.quality_high <= 1
                or self.quality_low == self.quality_high
            ):
                raise ValueError("Invalid quality interval")
        if self.price_version is not None and (
            not isinstance(self.price_version, str)
            or not self.price_version.strip()
            or len(self.price_version) > 160
            or not self.price_version.isprintable()
        ):
            raise ValueError("Invalid price version")
        if self.usd_per_1000 is not None and self.price_version is None:
            raise ValueError("Missing pricing evidence")


@dataclass(frozen=True)
class Release:
    version: str
    published: str
    rows: tuple[Result, ...]

    def select(self, task, identity):
        matches = sorted(
            (r for r in self.rows if r.task == task and r.identity == identity),
            key=lambda r: r.collected,
            reverse=True,
        )
        current = matches[0]
        if len(matches) < 2:
            return current, None
        previous = matches[1]
        # Full coverage prevents a changing subset of failures from driving a delta.
        comparable = (
            current.scored == current.scheduled == previous.scheduled == previous.scored
            and current.workload == previous.workload
        )
        return current, previous if comparable else None


def load_release(path: Path) -> Release | None:
    if APPROVED_SHA256 is None:
        return None
    try:
        doc = read_pinned(path, APPROVED_SHA256, 1_000_000)
        check_fields(
            doc,
            {
                "schema",
                "scope",
                "version",
                "published",
                "publish_results",
                "publish_text",
                "rows",
            },
        )
        if (
            doc["schema"] != "overview-v1"
            or doc["scope"] != "public"
            or doc["publish_results"] is not True
            or doc["publish_text"] is not False
            or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", doc["version"])
            or not isinstance(doc["rows"], list)
            or not 1 <= len(doc["rows"]) <= 1000
        ):
            raise ValueError("Unsupported public release")
        published = date.fromisoformat(doc["published"])
        if published.isoformat() != doc["published"]:
            raise ValueError("Invalid publication date")
        rows = tuple(Result(**item) for item in doc["rows"])
        keys = set()
        for row in rows:
            approval(row.source)
            row.validate(published)
            key = row.task, row.identity, row.collected
            if key in keys:
                raise ValueError("Ambiguous summary")
            keys.add(key)
        return Release(doc["version"], published.isoformat(), rows)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise ValueError("Could not verify the public release") from exc
