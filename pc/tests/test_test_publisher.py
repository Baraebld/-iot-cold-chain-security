from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

from pc.tools import test_publisher as tp
from shared.config_loader import DEFAULT_CONFIG_PATH, MqttCredentials, load_config


def test_build_payload_has_exact_fields() -> None:
    p = tp.build_payload("dev", "run-1", 7, "2026-11-29T18:00:00.000Z", 4.12345)
    assert p == {
        "device_id": "dev",
        "run_id": "run-1",
        "sequence": 7,
        "timestamp": "2026-11-29T18:00:00.000Z",
        "temperature_c": 4.123,
    }


def test_synthetic_values_are_seeded() -> None:
    s1, s2, s3 = tp.SyntheticTemperature(42), tp.SyntheticTemperature(42), tp.SyntheticTemperature(43)
    v1 = [s1.next() for _ in range(5)]
    assert v1 == [s2.next() for _ in range(5)]
    assert v1 != [s3.next() for _ in range(5)]
    assert all(3.0 < v < 5.0 for v in v1)


def test_run_id_format() -> None:
    assert re.fullmatch(r"test-\d{8}T\d{6}Z", tp.make_run_id())


class FakeInfo:
    def __init__(self, rc: int) -> None:
        self.rc = rc


def test_publish_one_increments_sequence_and_logs(tmp_path: Path, monkeypatch: Any) -> None:
    cfg = load_config(DEFAULT_CONFIG_PATH)
    pub = tp.TestPublisher(
        cfg, MqttCredentials("simulator", "x"), "run-x", 10, 42, "127.0.0.1", 1883, tmp_path / "sent.jsonl"
    )
    sent: list[tuple[str, str, int]] = []

    def fake_publish(topic: str, payload: str, qos: int) -> FakeInfo:
        sent.append((topic, payload, qos))
        return FakeInfo(mqtt.MQTT_ERR_SUCCESS if len(sent) < 3 else mqtt.MQTT_ERR_NO_CONN)

    monkeypatch.setattr(pub.client, "publish", fake_publish)
    for _ in range(3):
        pub.publish_one()

    seqs = [json.loads(p)["sequence"] for _, p, _ in sent]
    assert seqs == [1, 2, 3]
    assert {t for t, _, _ in sent} == {"lab/fridge01/sensors/primary"}
    assert {q for _, _, q in sent} == {1}
    lines = [json.loads(l) for l in (tmp_path / "sent.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [l["payload"]["sequence"] for l in lines] == [1, 2, 3]
    assert lines[2]["publish_rc"] == mqtt.MQTT_ERR_NO_CONN  # offline publish is recorded, not lost
    for _, p, _ in sent:
        obj = json.loads(p)
        assert set(obj) == {"device_id", "run_id", "sequence", "timestamp", "temperature_c"}
        assert obj["timestamp"].endswith("Z")
