from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from raspberry_pi.mqtt.subscriber import DailyJsonlWriter, Ingestion, build_record

T0 = datetime(2026, 11, 29, 18, 0, 0, 123000, tzinfo=timezone.utc)
TOPIC = "lab/fridge01/sensors/primary"


def test_valid_json_object() -> None:
    rec = build_record(TOPIC, b'{"sequence": 5, "temperature_c": 4.1}', 1, False, T0)
    assert rec["valid_json"] is True
    assert rec["payload"] == {"sequence": 5, "temperature_c": 4.1}
    assert rec["receive_time"] == "2026-11-29T18:00:00.123Z"
    assert rec["topic"] == TOPIC and rec["qos"] == 1 and rec["retain"] is False


@pytest.mark.parametrize(
    "payload",
    [b"{not json", b"", b'{"a": 1', b"hello", b'{"temperature_c": NaN-}', b"\x00\x01"],
)
def test_malformed_json_is_recorded_not_raised(payload: bytes) -> None:
    rec = build_record(TOPIC, payload, 0, False, T0)
    assert rec["valid_json"] is False
    assert "invalid JSON" in rec["error"]
    assert rec["payload_raw"] == payload.decode("utf-8")


def test_non_utf8_is_recorded_as_base64() -> None:
    rec = build_record(TOPIC, b"\xff\xfe\xfa", 0, False, T0)
    assert rec["valid_json"] is False
    assert "not UTF-8" in rec["error"]
    assert rec["payload_base64"] == "//76"


def test_valid_json_non_object_is_flagged() -> None:
    rec = build_record(TOPIC, b"42", 0, False, T0)
    assert rec["valid_json"] is True and rec["payload"] == 42
    assert "not an object" in rec["note"]


def test_writer_appends_daily_files(tmp_path: Path) -> None:
    w = DailyJsonlWriter(tmp_path)
    w.write({"n": 1}, T0)
    w.write({"n": 2}, T0)
    w.write({"n": 3}, datetime(2026, 11, 30, 0, 0, 1, tzinfo=timezone.utc))
    w.close()
    day1 = (tmp_path / "mqtt_raw_20261129.jsonl").read_text(encoding="utf-8").splitlines()
    day2 = (tmp_path / "mqtt_raw_20261130.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(l)["n"] for l in day1] == [1, 2]
    assert [json.loads(l)["n"] for l in day2] == [3]


class FakeMsg:
    def __init__(self, topic: str, payload: bytes) -> None:
        self.topic, self.payload, self.qos, self.retain = topic, payload, 1, False


def test_raw_logging_survives_bad_input_and_writer_failure(tmp_path: Path) -> None:
    ing = Ingestion(DailyJsonlWriter(tmp_path), store=None, validator=None, topic="lab/fridge01/#", qos=1)
    for payload in [b'{"sequence": 1}', b"{broken", b"\xff", b'{"sequence": 2}']:
        ing.on_message(None, None, FakeMsg(TOPIC, payload))  # type: ignore[arg-type]
    assert (ing.received, ing.errors) == (4, 0)

    # even an unexpected internal error (e.g. disk failure) must not propagate
    def boom(*_a: object, **_k: object) -> Path:
        raise OSError("disk full")

    ing.writer.write = boom  # type: ignore[method-assign]
    ing.on_message(None, None, FakeMsg(TOPIC, b'{"sequence": 3}'))  # type: ignore[arg-type]
    assert ing.errors == 1
    ing.writer.close()
    lines = list((tmp_path).glob("mqtt_raw_*.jsonl"))[0].read_text(encoding="utf-8").splitlines()
    assert [json.loads(l)["valid_json"] for l in lines] == [True, False, False, True]
