"""Message validation (shared/message_schemas.py) - runs on PC and Pi."""

from __future__ import annotations

import json
from typing import Any

import pytest

from shared.config_loader import DEFAULT_CONFIG_PATH, load_config
from shared.message_schemas import MESSAGE_TYPES, MessageValidator, load_schema

CFG = load_config(DEFAULT_CONFIG_PATH)
V = MessageValidator(CFG)
PRIMARY = CFG.topic("primary")
TS = "2026-11-30T10:00:00.000Z"


def env(**values: Any) -> dict[str, Any]:
    base = {"device_id": "fridge01-simulator", "run_id": "r1", "sequence": 1, "timestamp": TS, "sim_time_s": 10.0}
    base.update(values)
    return base


def b(obj: Any) -> bytes:
    return json.dumps(obj).encode()


@pytest.mark.parametrize("name", [mt.schema_file for mt in MESSAGE_TYPES.values()])
def test_schema_files_are_valid_draft_2020_12(name: str) -> None:
    load_schema(name)


def test_valid_messages_for_each_simulator_topic() -> None:
    assert V.validate(PRIMARY, b(env(temperature_c=4.2))).valid
    assert V.validate(CFG.topic("controller"), b(env(compressor_reported=1, defrost_reported=0))).valid
    assert V.validate(CFG.topic("energy"), b(env(power_w=105.0, energy_wh_cumulative=12.5))).valid


def test_valid_reference_and_alert_messages() -> None:
    ref = {"device_id": "fridge01-esp32-ref", "boot_id": "a1b2", "sequence": 3, "timestamp": TS,
           "time_synced": True, "temperature_c": 4.4, "sensor_status": "ok"}
    assert V.validate(CFG.topic("reference"), b(ref)).valid
    disc = dict(ref, temperature_c=None, sensor_status="disconnected", timestamp=None, time_synced=False)
    assert V.validate(CFG.topic("reference"), b(disc)).valid
    bad = dict(ref, temperature_c=None)  # status ok requires a number
    assert not V.validate(CFG.topic("reference"), b(bad)).valid
    alert = {"device_id": "fridge01-pi-detector", "run_id": None, "sequence": 1, "timestamp": TS, "alert_id": "a-1",
             "type": "heartbeat", "severity": "info", "detector": "heartbeat", "reason": "alive", "evidence": {}}
    assert V.validate(CFG.topic("alerts"), b(alert)).valid


@pytest.mark.parametrize(
    "payload, reason_part",
    [
        (b'{"device_id": "fridge01-simulator", "sequence": ', "invalid JSON"),                       # bad JSON
        (b(env()), "'temperature_c' is a required property"),                                         # missing field
        (b(env(sequence="3", temperature_c=4.1)), "sequence"),                                       # wrong type
        (b(env(temperature_c="4.2")), "temperature_c"),                                              # string temperature
        (b(env(device_id="fridge99-rogue", temperature_c=4.3)), "unknown device_id"),                # unknown device
        (b(env(temperature_c=4.2, extra=1)), "Additional properties"),                               # unexpected field
        (b(env(temperature_c=200.0)), "temperature_c"),                                              # out of range
        (b(env(timestamp="2026-11-30 10:00:00", temperature_c=4.2)), "timestamp"),                   # no Z / format
        (b(env(timestamp="2026-13-45T10:00:00Z", temperature_c=4.2)), "invalid timestamp value"),    # impossible date
        (b'{"device_id":"fridge01-simulator","run_id":"r","sequence":1,"timestamp":"' + TS.encode()
         + b'","sim_time_s":1,"temperature_c":NaN}', "non-finite"),                                  # NaN
        (b"[1,2,3]", "expected an object"),
        (b"\xff\xfe", "not UTF-8"),
        (b(env(sequence=True, temperature_c=4.2)), "sequence"),                                      # bool is not int
    ],
)
def test_invalid_primary_messages(payload: bytes, reason_part: str) -> None:
    r = V.validate(PRIMARY, payload)
    assert not r.valid
    assert reason_part in (r.reason or ""), r.reason


def test_controller_states_must_be_0_or_1() -> None:
    r = V.validate(CFG.topic("controller"), b(env(compressor_reported=2, defrost_reported=0)))
    assert not r.valid and "compressor_reported" in (r.reason or "")
    r = V.validate(CFG.topic("controller"), b(env(compressor_reported=True, defrost_reported=0)))
    assert not r.valid


def test_unknown_topic() -> None:
    r = V.validate("lab/fridge01/other", b(env()))
    assert not r.valid and r.message_type is None and "unknown topic" in (r.reason or "")


def test_result_exposes_device_and_sequence_when_parseable() -> None:
    r = V.validate(PRIMARY, b(env(device_id="fridge99-rogue", sequence=7, temperature_c=4.0)))
    assert (r.device_id, r.sequence) == ("fridge99-rogue", 7)
