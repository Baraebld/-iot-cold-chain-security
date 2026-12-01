"""Task 3.1: ingestion queue, detection engine isolation, heartbeat, alerts, replay == live, logs, config."""

from __future__ import annotations

import json
import logging
import queue
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from raspberry_pi import jsonlog
from raspberry_pi.alerts.schema import Alert, AlertDraft, comparable_payload, experiment_of, validate_payload
from raspberry_pi.alerts.sink import LiveAlertSink, MemoryAlertSink
from raspberry_pi.detection.base import Detector
from raspberry_pi.detection.crash_test import CrashTestDetector
from raspberry_pi.detection.engine import DetectionEngine
from raspberry_pi.detection.heartbeat import HeartbeatDetector
from raspberry_pi.detection.registry import load_detection_config
from raspberry_pi.mqtt.ingestion import DailyJsonlWriter, IngestedMessage, Ingestion, QueueWorker, store_message
from raspberry_pi.mqtt.storage import MessageStore
from raspberry_pi.tools import replay_detect
from shared.config_loader import DEFAULT_CONFIG_PATH, ConfigError, load_config
from shared.message_schemas import MessageValidator

CFG = load_config(DEFAULT_CONFIG_PATH)
V = MessageValidator(CFG)
T = {k: CFG.topic(k) for k in ("primary", "controller", "energy", "alerts")}


def payload(kind: str, seq: int, run_id: str = "r1", **extra: Any) -> bytes:
    p: dict[str, Any] = {"device_id": "fridge01-simulator", "run_id": run_id, "sequence": seq,
                         "timestamp": f"2026-11-30T10:{seq // 60 % 60:02d}:{seq % 60:02d}.000Z", "sim_time_s": seq * 10.0}
    p.update({"primary": {"temperature_c": 4.0}, "controller": {"compressor_reported": 1, "defrost_reported": 0},
              "energy": {"power_w": 105.0, "energy_wh_cumulative": seq * 0.29}}[kind])
    p.update(extra)
    return json.dumps(p).encode()


def stream(n: int, run_id: str = "r1") -> list[tuple[str, bytes]]:
    """n steps of the three simulator topics."""
    return [(T[k], payload(k, s, run_id)) for s in range(1, n + 1) for k in ("primary", "controller", "energy")]


def msgs(n: int, run_id: str = "r1") -> list[IngestedMessage]:
    out = []
    for i, (topic, body) in enumerate(stream(n, run_id)):
        r = V.validate(topic, body)
        out.append(IngestedMessage(topic, f"2026-11-30T12:00:{i // 1000:02d}.{i % 1000:03d}Z", r.valid, r.message_type,
                                   r.payload, r.reason, len(body), body))
    return out


def fixed_clock() -> str:
    return "2026-11-30T12:00:00.000Z"


# --- ingestion -> internal queue -> worker --------------------------------------------------------

def test_ingestion_puts_validated_messages_on_queue(tmp_path: Path) -> None:
    q: queue.Queue[IngestedMessage] = queue.Queue()
    ing = Ingestion(DailyJsonlWriter(tmp_path), None, V, "lab/fridge01/#", 1, out_queue=q, skip_topics=(T["alerts"],))
    for topic, body in stream(2) + [(T["primary"], b"{broken"), (T["alerts"], b"{}")]:
        ing.handle(topic, body)
    got = [q.get_nowait() for _ in range(q.qsize())]
    assert len(got) == 7 and (ing.received, ing.valid, ing.invalid) == (7, 6, 1)  # own alert topic skipped
    assert got[0].valid and got[0].message_type == "primary" and got[0].run_id == "r1" and got[0].sequence == 1
    assert not got[-1].valid and "JSON" in (got[-1].reason or "")
    ing.writer.close()


def test_full_queue_drops_instead_of_blocking(tmp_path: Path) -> None:
    q: queue.Queue[IngestedMessage] = queue.Queue(maxsize=2)
    ing = Ingestion(None, None, V, "#", 1, out_queue=q)
    for topic, body in stream(2):
        ing.handle(topic, body)
    assert q.qsize() == 2 and ing.dropped == 4 and ing.errors == 0


def test_worker_survives_sink_errors(tmp_path: Path) -> None:
    q: queue.Queue[IngestedMessage] = queue.Queue()
    seen: list[int] = []

    def sink(m: IngestedMessage) -> None:
        if m.sequence == 2:
            raise OSError("disk full")
        seen.append(m.sequence or 0)

    w = QueueWorker(q, sink, "t")
    w.start()
    for m in msgs(3)[::3]:  # primaries 1..3
        q.put(m)
    w.stop()
    assert seen == [1, 3] and w.errors == 1 and w.processed == 2


def test_storage_sink_stores_valid_and_invalid(tmp_path: Path) -> None:
    store = MessageStore(tmp_path / "db.sqlite")
    for m in msgs(2):
        store_message(store, m)
    r = V.validate(T["primary"], b'{"x": 1}')
    store_message(store, IngestedMessage(T["primary"], "2026-11-30T12:00:00.000Z", False, "primary", r.payload,
                                         r.reason, 8, b'{"x": 1}'))
    c = store.counts()
    assert (c["primary_temperature"], c["controller_telemetry"], c["energy"], c["invalid_messages"]) == (2, 2, 2, 1)


def test_message_record_round_trip() -> None:
    for m in msgs(1):
        back = IngestedMessage.from_record(json.loads(json.dumps(m.to_record())))
        assert back == m  # raw bytes are not compared


# --- heartbeat -----------------------------------------------------------------------------------

def run_engine(ms: Iterable[IngestedMessage], *dets: Detector, mode: str = "live", max_errors: int = 5) -> tuple[
        DetectionEngine, list[Alert]]:
    sink = MemoryAlertSink()
    eng = DetectionEngine(dets, sink, mode=mode, max_errors=max_errors, clock=fixed_clock)
    for m in ms:
        eng.process(m)
    return eng, sink.alerts


def test_heartbeat_first_seen_and_every_interval() -> None:
    _, alerts = run_engine(msgs(1000), HeartbeatDetector(interval_sim_s=3600))  # sim 10 .. 10000 s
    assert [a.evidence["sim_time_s"] for a in alerts] == [10.0, 3610.0, 7210.0]
    assert [a.sequence for a in alerts] == [1, 2, 3]
    a = alerts[1]
    assert a.type == "heartbeat" and a.severity == "info" and a.detector == "heartbeat" and a.run_id == "r1"
    assert a.evidence["messages_since_last"] == {"controller": 360, "energy": 360, "primary": 360}
    assert a.timestamp == a.triggering_messages[0]["receive_time"]
    assert all(validate_payload(x.to_payload()) == [] for x in alerts)


def test_heartbeat_per_run_and_counts_invalid() -> None:
    ms = msgs(2, "r1") + msgs(2, "r2.r2")
    bad = V.validate(T["primary"], payload("primary", 3, "r1", temperature_c="hot"))
    ms.append(IngestedMessage(T["primary"], "2026-11-30T12:01:00.000Z", False, "primary", bad.payload, bad.reason))
    ms += msgs(400, "r1")[-3:]  # r1 step 400 -> sim 4000 s
    _, alerts = run_engine(ms, HeartbeatDetector(interval_sim_s=3600))
    assert [(a.run_id, a.experiment_id, a.sequence) for a in alerts] == [("r1", "r1", 1), ("r2.r2", "r2", 1),
                                                                         ("r1", "r1", 2)]
    assert alerts[-1].evidence["messages_since_last"]["invalid"] == 1


def test_heartbeat_rejects_bad_interval() -> None:
    with pytest.raises(ValueError):
        HeartbeatDetector(interval_sim_s=0)


# --- isolation -----------------------------------------------------------------------------------

class Boom(Detector):
    name = "boom"

    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        raise KeyError("missing state")


class BadReturn(Detector):
    name = "bad_return"

    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        return [{"type": "not a draft"}]  # type: ignore[list-item]


def test_crashing_detector_raises_health_alerts_and_is_disabled() -> None:
    eng, alerts = run_engine(msgs(1300), Boom(), HeartbeatDetector(), max_errors=3)
    health = [a for a in alerts if a.type == "detector_health"]
    beats = [a for a in alerts if a.type == "heartbeat"]
    assert [a.severity for a in health] == ["high", "high", "critical"]
    assert all(a.detector == "engine" and a.evidence["detector"] == "boom" for a in health)
    assert health[-1].evidence["disabled"] is True and "disabled" in health[-1].reason
    assert health[0].evidence["error_type"] == "KeyError" and health[0].triggering_messages
    assert len(beats) == 4  # the healthy detector kept running: sim 10, 3610, 7210, 10810
    st = eng.stats()["detectors"]
    assert st["boom"] == {**st["boom"], "enabled": False, "errors": 3}
    assert st["heartbeat"]["errors"] == 0 and st["heartbeat"]["processed"] == 3900
    assert all(validate_payload(a.to_payload()) == [] for a in alerts)


def test_invalid_return_value_counts_as_crash() -> None:
    eng, alerts = run_engine(msgs(1), BadReturn())
    assert eng.stats()["detectors"]["bad_return"]["errors"] == 3
    assert alerts[0].evidence["error_type"] == "TypeError"


def test_crash_test_detector() -> None:
    _, alerts = run_engine(msgs(500), CrashTestDetector(every_n=100), HeartbeatDetector())
    assert sum(a.type == "detector_health" for a in alerts) == 5  # primaries 100..500, disabled at the 5th


def test_engine_skips_own_alerts_and_rejects_duplicate_names() -> None:
    eng, alerts = run_engine([IngestedMessage(T["alerts"], "2026-11-30T12:00:00.000Z", True, "alerts", {"x": 1})],
                             HeartbeatDetector())
    assert eng.skipped == 1 and eng.messages == 0 and alerts == []
    with pytest.raises(ValueError):
        DetectionEngine([HeartbeatDetector(), HeartbeatDetector()], MemoryAlertSink())


def test_replay_equals_live_for_the_same_input() -> None:
    ms = msgs(800) + msgs(50, "other")
    _, live = run_engine(ms, Boom(), HeartbeatDetector(), mode="live", max_errors=2)
    _, rep = run_engine(ms, Boom(), HeartbeatDetector(), mode="replay", max_errors=2)
    assert len(live) == len(rep) > 3
    assert [a.comparable() for a in live] == [a.comparable() for a in rep]
    assert live[0].mode == "live" and rep[0].mode == "replay" and live[0].alert_id != rep[0].alert_id


# --- alerts: schema, sink, storage ---------------------------------------------------------------

def test_alert_draft_validation_and_experiment_id() -> None:
    with pytest.raises(ValueError):
        AlertDraft("x", "urgent", "r", None, "2026-11-30T12:00:00.000Z")
    assert experiment_of("spoof-offset-sub.r2") == "spoof-offset-sub" and experiment_of(None) is None


def test_live_sink_writes_jsonl_db_and_publishes(tmp_path: Path) -> None:
    store = MessageStore(tmp_path / "db.sqlite")
    sent: list[tuple[str, str]] = []
    sink = LiveAlertSink(T["alerts"], lambda t, p: sent.append((t, p)), store, tmp_path / "alerts")
    eng = DetectionEngine([HeartbeatDetector()], sink, clock=fixed_clock)
    for m in msgs(400):
        eng.process(m)
    sink.close()
    assert len(sent) == 2 and sent[0][0] == T["alerts"]
    assert V.validate(T["alerts"], sent[0][1].encode()).valid  # the ingest service accepts our alerts
    # the ingest service stores the same alert again from MQTT: kept once (unique alert_id)
    store_message(store, IngestedMessage(T["alerts"], "2026-11-30T12:00:05.000Z", True, "alerts", json.loads(sent[0][1])))
    rows = store.conn.execute("SELECT alert_id, type, severity, detector, run_id FROM alerts").fetchall()
    assert len(rows) == 2 and rows[0][1:] == ("heartbeat", "info", "heartbeat", "r1")
    lines = list((tmp_path / "alerts").glob("alerts_*.jsonl"))[0].read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["alert_id"] for x in lines] == [r[0] for r in rows]


def test_live_sink_survives_broker_and_db_failures(tmp_path: Path) -> None:
    store = MessageStore(tmp_path / "db.sqlite")

    def down(_t: str, _p: str) -> None:
        raise RuntimeError("broker down")

    sink = LiveAlertSink(T["alerts"], down, store, tmp_path / "alerts")
    eng = DetectionEngine([HeartbeatDetector()], sink, clock=fixed_clock)
    eng.process(msgs(1)[0])
    store.conn.close()  # DB gone as well
    eng.process(msgs(400)[-3])
    sink.close()
    assert sink.counts["publish_errors"] == 2 and sink.counts["db_errors"] == 1
    assert len(list((tmp_path / "alerts").glob("*.jsonl"))[0].read_text(encoding="utf-8").splitlines()) == 2


# --- replay tool ---------------------------------------------------------------------------------

def heartbeat_only(tmp_path: Path) -> str:
    p = tmp_path / "heartbeat_only.yaml"
    p.write_text("detectors: [{type: heartbeat, params: {interval_sim_s: 3600}}]\n", encoding="utf-8")
    return str(p)


def test_replay_tool_input_log_and_db_match_live(tmp_path: Path) -> None:
    """Simulate the live service: messages -> input log + engine -> DB alerts; then replay both ways."""
    store = MessageStore(tmp_path / "db.sqlite")
    sink = LiveAlertSink(T["alerts"], None, store, None)
    eng = DetectionEngine([HeartbeatDetector()], sink, mode="live")
    log_w = DailyJsonlWriter(tmp_path, prefix="detect_input")
    from datetime import datetime, timezone
    day = datetime(2026, 11, 30, tzinfo=timezone.utc)
    for m in msgs(800, "run-a") + msgs(10, "run-b"):
        log_w.write(m.to_record(), day)
        eng.process(m)
        store_message(store, m)  # what the ingest service stores
    log_w.close()
    store.close()
    inp = str(next(tmp_path.glob("detect_input_*.jsonl")))
    db = str(tmp_path / "db.sqlite")
    hb = ["--detection-config", heartbeat_only(tmp_path)]  # same detector set as the simulated live engine
    assert replay_detect.main(["--input", inp, "--run-id", "run-a", "--compare-db", db, "--quiet", *hb]) == 0
    assert replay_detect.main(["--db", db, "--run-id", "run-a", "--compare-db", db, "--quiet", *hb]) == 0
    out = tmp_path / "rep.jsonl"
    assert replay_detect.main(["--input", inp, "--out", str(out), "--quiet", *hb]) == 0
    assert len(out.read_text(encoding="utf-8").splitlines()) == 4  # run-a: 3 beats, run-b: 1
    # a changed live alert is noticed
    con = sqlite3.connect(db)
    con.execute("UPDATE alerts SET payload_json = replace(payload_json, 'heartbeat #2', 'heartbeat #9')")
    con.commit()
    con.close()
    assert replay_detect.main(["--input", inp, "--run-id", "run-a", "--compare-db", db, "--quiet", *hb]) == 1


def test_compare_reports_first_difference() -> None:
    a = {"run_id": "r", "detector": "d", "sequence": 1, "reason": "x", "alert_id": "1", "mode": "live"}
    ok, lines = replay_detect.compare([a], [{**a, "alert_id": "2", "mode": "replay"}])
    assert ok
    ok, lines = replay_detect.compare([a], [{**a, "reason": "y"}])
    assert not ok and "reason" in lines[-1]
    assert comparable_payload(a) == {"run_id": "r", "detector": "d", "sequence": 1, "reason": "x"}


# --- logs and config -----------------------------------------------------------------------------

def test_json_logs_have_timestamp_service_and_run_id(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    jsonlog.setup("coldchain-test", "INFO", tmp_path)
    logging.getLogger("x").info("hello %s", "pi", extra={"run_id": "r1"})
    for h in logging.getLogger().handlers:
        h.flush()
    rec = json.loads((tmp_path / "coldchain-test.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert rec["msg"] == "hello pi" and rec["run_id"] == "r1" and rec["service"] == "coldchain-test"
    assert rec["ts"].endswith("Z") and rec["level"] == "INFO"
    logging.getLogger().handlers.clear()


def test_detection_config(tmp_path: Path) -> None:
    d = load_detection_config()
    expected = ["heartbeat", "reference_check", "timestamp_check", "sequence_check", "duplicate_check",
                "cycle_monitor", "state_consistency", "energy_monitor"]
    assert [n for n, _ in d.detectors] == expected  # crash_test is disabled
    assert [x.name for x in d.build()] == expected
    bad = tmp_path / "d.yaml"
    bad.write_text("detectors: [{type: nope}]\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="type"):
        load_detection_config(bad)
    bad.write_text("detectors: [{type: heartbeat, params: {interval_sim_s: -1}}]\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="interval"):
        load_detection_config(bad)


def test_service_units_never_bind_to_mosquitto() -> None:
    from shared.config_loader import REPO_ROOT
    for name in ("coldchain-ingest", "coldchain-detect"):
        text = (REPO_ROOT / "raspberry_pi" / "services" / f"{name}.service").read_text(encoding="utf-8")
        lines = [x.strip() for x in text.splitlines() if x.strip() and not x.startswith("#")]
        assert "Restart=on-failure" in lines and "WantedBy=multi-user.target" in lines
        assert any(x.startswith("After=") and "mosquitto.service" in x for x in lines)
        assert not any(x.split("=")[0] in ("Requires", "BindsTo", "PartOf", "Requisite") for x in lines)


def test_db_replay_uses_arrival_order_when_receive_times_tie(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """All messages in the same millisecond: only ingest_seq preserves the live order (heartbeat counts)."""
    import raspberry_pi.mqtt.ingestion as ingmod
    from datetime import datetime, timezone
    monkeypatch.setattr(ingmod, "utc_now", lambda: datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc))
    q: queue.Queue[IngestedMessage] = queue.Queue()
    ing = Ingestion(None, None, V, "#", 1, out_queue=q)
    # energy before primary inside each step: table order alone would re-sort it
    for s in range(1, 801):
        for k in ("energy", "controller", "primary"):
            ing.handle(T[k], payload(k, s, "tie"))
    store = MessageStore(tmp_path / "db.sqlite")
    eng = DetectionEngine([HeartbeatDetector()], LiveAlertSink(T["alerts"], None, store, None))
    while not q.empty():
        m = q.get_nowait()
        eng.process(m)
        store_message(store, m)
    assert {m for (m,) in store.conn.execute("SELECT DISTINCT receive_time FROM energy")} == {"2026-11-30T12:00:00.000Z"}
    store.close()
    db = str(tmp_path / "db.sqlite")
    assert replay_detect.main(["--db", db, "--run-id", "tie", "--compare-db", db, "--quiet",
                               "--detection-config", heartbeat_only(tmp_path)]) == 0


# --- Task 3.6: fault-injection test flag + alerts table columns ----------------------------------

def test_fault_inject_flag_isolates_one_real_detector() -> None:
    from raspberry_pi.detection import fault_inject
    from raspberry_pi.detection.sensor_integrity import SequenceCheckDetector

    dets = [HeartbeatDetector(), SequenceCheckDetector()]
    info = fault_inject.apply(dets, "sequence_check:10")
    assert info == {"detector": "sequence_check", "after_n": 10, "flag": "COLDCHAIN_FAULT_INJECT"}
    ms = msgs(1300)
    ms.insert(1200, IngestedMessage(T["primary"], "2026-11-30T15:00:00.000Z", True, "primary",
                                    json.loads(payload("primary", 999, "r9"))))   # new run -> heartbeat
    eng, alerts = run_engine(ms, *dets, max_errors=5)
    health = [a for a in alerts if a.type == "detector_health"]
    assert len(health) == 5 and health[-1].evidence["disabled"] is True
    assert {a.evidence["error_type"] for a in health} == {"InjectedFault"}
    beats = [a.run_id for a in alerts if a.type == "heartbeat"]
    assert sorted(beats) == ["r1", "r1", "r1", "r1", "r9"]                          # others keep going
    assert alerts.index(health[-1]) < max(i for i, a in enumerate(alerts) if a.type == "heartbeat")
    st = eng.stats()["detectors"]
    assert st["sequence_check"]["enabled"] is False and st["heartbeat"]["processed"] == 3901
    assert eng.messages == 3901                                                       # ingestion untouched
    with pytest.raises(ValueError):
        fault_inject.apply(dets, "no_such_detector")
    with pytest.raises(ValueError):
        fault_inject.parse_spec(":5")


def test_alerts_table_has_experiment_id_and_evidence(tmp_path: Path) -> None:
    store = MessageStore(tmp_path / "db.sqlite")
    _, alerts = run_engine(msgs(2, "exp-a.r2"), HeartbeatDetector())
    p = alerts[0].to_payload()
    store.insert_valid("alerts", T["alerts"], "2026-11-30T12:00:00.000Z", p)
    row = store.conn.execute("SELECT type, severity, timestamp, experiment_id, detector, evidence FROM alerts").fetchone()
    assert row[:5] == ("heartbeat", "info", p["timestamp"], "exp-a", "heartbeat")
    assert json.loads(row[5]) == p["evidence"]

