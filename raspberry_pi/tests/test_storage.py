from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from raspberry_pi.mqtt.storage import MessageStore
from raspberry_pi.mqtt.subscriber import DailyJsonlWriter, Ingestion
from shared.config_loader import DEFAULT_CONFIG_PATH, load_config
from shared.message_schemas import MessageValidator

CFG = load_config(DEFAULT_CONFIG_PATH)
TS = "2026-11-30T10:00:00.000Z"


def msg(seq: int, **values: object) -> bytes:
    p = {"device_id": "fridge01-simulator", "run_id": "r1", "sequence": seq, "timestamp": TS,
         "sim_time_s": 10.0 * seq, **values}
    return json.dumps(p).encode()


def make(tmp_path: Path) -> tuple[Ingestion, MessageStore]:
    store = MessageStore(tmp_path / "db.sqlite")
    ing = Ingestion(DailyJsonlWriter(tmp_path / "raw"), store, MessageValidator(CFG), "lab/fridge01/#", 1)
    return ing, store


def test_valid_messages_go_to_their_tables_with_receive_time(tmp_path: Path) -> None:
    ing, store = make(tmp_path)
    ing.handle(CFG.topic("primary"), msg(1, temperature_c=4.1))
    ing.handle(CFG.topic("controller"), msg(1, compressor_reported=1, defrost_reported=0))
    ing.handle(CFG.topic("energy"), msg(1, power_w=105.0, energy_wh_cumulative=0.29))
    c = store.counts()
    assert (c["primary_temperature"], c["controller_telemetry"], c["energy"], c["invalid_messages"]) == (1, 1, 1, 0)
    row = store.conn.execute("SELECT receive_time, run_id, sequence, temperature_c, payload_json FROM primary_temperature").fetchone()
    assert row[0].endswith("Z") and row[1:4] == ("r1", 1, 4.1)
    assert json.loads(row[4])["temperature_c"] == 4.1
    assert store.conn.execute("SELECT compressor_reported FROM controller_telemetry").fetchone()[0] == 1


def test_invalid_messages_stored_with_reason_never_raise(tmp_path: Path) -> None:
    ing, store = make(tmp_path)
    bad = [
        (CFG.topic("primary"), b"{oops"),
        (CFG.topic("primary"), msg(2)),
        (CFG.topic("primary"), msg(3, temperature_c="4.2")),
        (CFG.topic("primary"), b"\xff\x00"),
        ("lab/fridge01/unknown", msg(4, temperature_c=1.0)),
    ]
    for topic, payload in bad:
        ing.handle(topic, payload)
    assert (ing.received, ing.valid, ing.invalid, ing.errors) == (5, 0, 5, 0)
    rows = store.conn.execute("SELECT topic, reason, payload_text, payload_base64, sequence FROM invalid_messages ORDER BY id").fetchall()
    assert len(rows) == 5
    assert "invalid JSON" in rows[0][1] and rows[0][2] == "{oops"
    assert "required property" in rows[1][1] and rows[1][4] == 2
    assert rows[3][2] is None and rows[3][3] == "/wA="           # binary kept as base64
    assert "unknown topic" in rows[4][1]
    raw = list((tmp_path / "raw").glob("*.jsonl"))[0].read_text(encoding="utf-8").splitlines()
    assert len(raw) == 5 and all(json.loads(l)["valid"] is False for l in raw)


def test_db_failure_does_not_crash_ingestion(tmp_path: Path) -> None:
    ing, store = make(tmp_path)
    store.conn.close()  # simulate a broken database
    ing.handle(CFG.topic("primary"), msg(1, temperature_c=4.0))
    assert ing.errors == 1
    # raw log was still written before the DB failure
    assert len(list((tmp_path / "raw").glob("*.jsonl"))[0].read_text(encoding="utf-8").splitlines()) == 1


def test_tables_persist_and_schema_version(tmp_path: Path) -> None:
    s = MessageStore(tmp_path / "x.db")
    s.close()
    conn = sqlite3.connect(tmp_path / "x.db")
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"primary_temperature", "controller_telemetry", "energy", "reference_temperature", "alerts",
            "invalid_messages"} <= names
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 3  # 2: unique alert_id, 3: ingest_seq (Task 3.1)
    idx = conn.execute("SELECT sql FROM sqlite_master WHERE name='idx_alerts_alert_id'").fetchone()[0]
    assert "UNIQUE" in idx
