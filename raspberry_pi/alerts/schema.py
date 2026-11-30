"""Alert objects (Task 3.1). The wire / storage format is shared/schemas/alert.schema.json.

Fields: alert_id, type, severity, detector, timestamp (event time = Pi receive time of the triggering
message), experiment_id / run_id, triggering message refs, evidence dict, reason text; plus sequence
(per run_id), sim_time_s, mode (live / replay) and emitted_time (wall clock).

Deterministic fields (everything except alert_id, emitted_time and mode) are identical between live
detection and an offline replay of the same input: `comparable()` returns exactly those.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from jsonschema import Draft202012Validator

from shared.message_schemas import load_schema

DETECTOR_DEVICE_ID = "fridge01-pi-detector"
SEVERITIES = ("info", "low", "medium", "high", "critical")
NON_DETERMINISTIC = ("alert_id", "emitted_time", "mode")
_REPEAT_SUFFIX = re.compile(r"\.r\d+$")
_VALIDATOR = Draft202012Validator(load_schema("alert.schema.json"))


def experiment_of(run_id: str | None) -> str | None:
    """experiment_id of a run: the run_id without a repeat suffix (spoof-offset-sub.r2 -> spoof-offset-sub)."""
    return _REPEAT_SUFFIX.sub("", run_id) if run_id else None


@dataclass(frozen=True)
class AlertDraft:
    """What a detector returns; the engine turns it into an Alert (ids, sequence, detector name)."""

    type: str
    severity: str
    reason: str
    run_id: str | None
    timestamp: str                       # event time, normally the triggering message's receive_time
    evidence: dict[str, Any] = field(default_factory=dict)
    triggering_messages: tuple[dict[str, Any], ...] = ()
    sim_time_s: float | None = None

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"severity must be one of {SEVERITIES}, got {self.severity!r}")


@dataclass(frozen=True)
class Alert:
    alert_id: str
    type: str
    severity: str
    detector: str
    timestamp: str
    emitted_time: str
    run_id: str | None
    experiment_id: str | None
    sequence: int
    reason: str
    evidence: dict[str, Any]
    triggering_messages: tuple[dict[str, Any], ...] = ()
    sim_time_s: float | None = None
    mode: str = "live"
    device_id: str = DETECTOR_DEVICE_ID

    def to_payload(self) -> dict[str, Any]:
        d = asdict(self)
        d["triggering_messages"] = list(self.triggering_messages)
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_payload(), separators=(",", ":"), ensure_ascii=False, sort_keys=True)

    def comparable(self) -> dict[str, Any]:
        d = self.to_payload()
        for k in NON_DETERMINISTIC:
            d.pop(k, None)
        return json.loads(json.dumps(d, sort_keys=True))  # normalise tuples / floats like a JSON round trip


def validate_payload(payload: dict[str, Any]) -> list[str]:
    """Schema errors of an alert payload (empty list = valid)."""
    return [e.message for e in _VALIDATOR.iter_errors(payload)]


def comparable_payload(payload: dict[str, Any]) -> dict[str, Any]:
    d = dict(payload)
    for k in NON_DETERMINISTIC:
        d.pop(k, None)
    return json.loads(json.dumps(d, sort_keys=True))
