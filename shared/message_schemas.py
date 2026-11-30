"""MQTT message types, JSON Schemas and validation, shared by PC (tests) and Pi (ingestion).

validate() never raises for any payload content. It returns a ValidationResult with
either the parsed payload or a human-readable reason, checked in this order:
    unknown topic -> not UTF-8 -> invalid JSON (incl. NaN/Infinity) -> not an object
    -> JSON Schema violations -> invalid timestamp value -> unknown device_id
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator
from jsonschema.exceptions import best_match

from shared.config_loader import REPO_ROOT, AppConfig

SCHEMA_DIR = REPO_ROOT / "shared" / "schemas"


@dataclass(frozen=True)
class MessageType:
    key: str          # topic name in default.yaml "topics"
    schema_file: str


MESSAGE_TYPES: dict[str, MessageType] = {
    "primary": MessageType("primary", "primary_temperature.schema.json"),
    "controller": MessageType("controller", "controller_telemetry.schema.json"),
    "energy": MessageType("energy", "energy.schema.json"),
    "reference": MessageType("reference", "reference_temperature.schema.json"),
    "alerts": MessageType("alerts", "alert.schema.json"),
}


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    message_type: str | None          # key of MESSAGE_TYPES, None for unknown topic
    payload: Any                      # parsed JSON (if parseable), else None
    reason: str | None                # why it is invalid, None if valid

    @property
    def device_id(self) -> str | None:
        return self.payload.get("device_id") if isinstance(self.payload, dict) and isinstance(self.payload.get("device_id"), str) else None

    @property
    def sequence(self) -> int | None:
        s = self.payload.get("sequence") if isinstance(self.payload, dict) else None
        return s if isinstance(s, int) and not isinstance(s, bool) else None


def load_schema(name: str, schema_dir: Path = SCHEMA_DIR) -> dict[str, Any]:
    schema = json.loads((schema_dir / name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return schema


def _reject_constant(name: str) -> float:
    raise ValueError(f"non-finite number {name} is not allowed")


def parse_json_strict(text: str) -> Any:
    """json.loads that rejects NaN / Infinity (not valid JSON, and they defeat range checks)."""
    return json.loads(text, parse_constant=_reject_constant)


class MessageValidator:
    def __init__(self, cfg: AppConfig, schema_dir: Path = SCHEMA_DIR) -> None:
        self._topic_to_type: dict[str, str] = {}
        self._validators: dict[str, Draft202012Validator] = {}
        for key, mt in MESSAGE_TYPES.items():
            if key in cfg.topics:
                self._topic_to_type[cfg.topics[key]] = key
                self._validators[key] = Draft202012Validator(load_schema(mt.schema_file, schema_dir))
        self._known_devices: Mapping[str, tuple[str, ...]] = cfg.known_devices

    def message_type_for(self, topic: str) -> str | None:
        return self._topic_to_type.get(topic)

    def validate(self, topic: str, payload: bytes) -> ValidationResult:
        mtype = self.message_type_for(topic)
        if mtype is None:
            return ValidationResult(False, None, None, f"unknown topic {topic!r}")
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            return ValidationResult(False, mtype, None, f"payload is not UTF-8: {exc.reason} at byte {exc.start}")
        try:
            obj = parse_json_strict(text)
        except json.JSONDecodeError as exc:
            return ValidationResult(False, mtype, None, f"invalid JSON: {exc.msg} (line {exc.lineno} col {exc.colno})")
        except ValueError as exc:
            return ValidationResult(False, mtype, None, f"invalid JSON: {exc}")
        if not isinstance(obj, dict):
            return ValidationResult(False, mtype, obj, f"JSON value is a {type(obj).__name__}, expected an object")

        errors = list(self._validators[mtype].iter_errors(obj))
        if errors:
            first = best_match(errors)
            where = "/".join(str(p) for p in first.absolute_path) or "(root)"
            more = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
            return ValidationResult(False, mtype, obj, f"schema: {where}: {first.message}{more}")

        ts = obj.get("timestamp")
        if isinstance(ts, str):
            try:
                datetime.fromisoformat(ts[:-1] + "+00:00")
            except ValueError:
                return ValidationResult(False, mtype, obj, f"invalid timestamp value {ts!r}")

        allowed = self._known_devices.get(mtype)
        if allowed is not None and obj["device_id"] not in allowed:
            return ValidationResult(False, mtype, obj, f"unknown device_id {obj['device_id']!r} for topic {mtype}")
        return ValidationResult(True, mtype, obj, None)
