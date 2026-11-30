"""UTC timestamp helpers. All project timestamps are ISO-8601 UTC with a 'Z' suffix."""

from __future__ import annotations

from datetime import datetime, timezone


def utc_now() -> datetime:
    """Current time as an aware UTC datetime."""
    return datetime.now(timezone.utc)


def to_iso_z(dt: datetime) -> str:
    """Format an aware datetime as e.g. '2026-11-29T18:00:00.123Z' (millisecond precision)."""
    if dt.tzinfo is None:
        raise ValueError("naive datetime: timestamps must be timezone-aware UTC")
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def utc_now_iso() -> str:
    """Current UTC time as ISO-8601 with 'Z'."""
    return to_iso_z(utc_now())


def parse_iso_z(text: str) -> datetime:
    """Parse an ISO-8601 'Z' timestamp produced by to_iso_z (or without milliseconds)."""
    if not text.endswith("Z"):
        raise ValueError(f"timestamp must end with 'Z': {text!r}")
    return datetime.fromisoformat(text[:-1] + "+00:00")
