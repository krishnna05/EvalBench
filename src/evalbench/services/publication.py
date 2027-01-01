"""Public permissions are reviewed separately from the files they authorize."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from evalbench.pipelines.prompts import ID


@dataclass(frozen=True)
class Approval:
    """An entry permits summaries only unless further rights are explicitly granted."""

    history_license: str | None = None
    text_fields: frozenset[str] = frozenset()
    predictor: bool = False


APPROVED_SOURCES: dict[str, Approval] = {}


def approval(source: str) -> Approval:
    if (
        not ID.fullmatch(source)
        or source in {"pilot-v1", "fixture", "synthetic"}
        or source not in APPROVED_SOURCES
    ):
        raise ValueError("Unapproved publication source")
    return APPROVED_SOURCES[source]


def check_fields(obj, required, optional=()):
    if (
        not isinstance(obj, dict)
        or not required <= obj.keys()
        or obj.keys() - required - set(optional)
    ):
        raise ValueError("Unexpected publication fields")


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def read_pinned(path: Path, digest: str, limit: int) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Unverified public artifact")
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    if not isinstance(doc, dict):
        raise ValueError("Expected a JSON object")
    return doc
