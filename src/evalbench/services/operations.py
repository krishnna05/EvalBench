"""Dashboard diagnostics. Never serialize exceptions, paths or visitor inputs."""

import json
import logging
from datetime import UTC, date, datetime
from time import monotonic

from evalbench import __version__

logger = logging.getLogger("evalbench.operations")
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False


def checked(component, loader, *args):
    """Return (value, failed), distinguishing an optional absence from a bad file."""
    if component not in ("overview", "history", "predictor", "pricing", "methodology"):
        raise ValueError("Unknown dashboard component")
    started = monotonic()
    value = None
    try:
        value = loader(*args)
        status = "absent" if value is None else "ready"
    except (ValueError, OSError) as exc:
        status = "io_error" if isinstance(exc, OSError) else "verification_failed"
    failed = status in ("io_error", "verification_failed")
    logger.log(
        logging.WARNING if failed else logging.INFO,
        json.dumps(
            dict(
                event="artifact_check",
                component=component,
                status=status,
                app_version=__version__,
                elapsed_ms=round((monotonic() - started) * 1000, 2),
                timestamp=datetime.now(UTC).isoformat(),
            )
        ),
    )
    return value, failed


def age_label(stamp, today=None):
    if isinstance(stamp, str):
        stamp = date.fromisoformat(stamp)
    days = ((today or datetime.now(UTC).date()) - stamp).days
    if days < 0:
        return "future date in UTC"
    if days == 0:
        return "today (UTC)"
    return f"{days:,} day{'s' if days != 1 else ''} ago"
