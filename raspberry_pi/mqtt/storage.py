"""SQLite store for ingested MQTT messages on the Pi (~/coldchain/data/coldchain.db).

One table per message type, plus invalid_messages. Every row has receive_time (UTC, set
by the Pi), the topic and the full original payload (payload_json) next to the extracted
value columns, so nothing is lost if the schema changes later.
"""

from __future__ import annotations

import base64
import json
import sqlite3
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

COMMON_COLUMNS = [
    ("receive_time", "TEXT NOT NULL"),
    ("topic", "TEXT NOT NULL"),
    ("device_id", "TEXT"),
    ("run_id", "TEXT"),
    ("sequence", "INTEGER"),
    ("timestamp", "TEXT"),
    ("sim_time_s", "REAL"),
]

# message type -> (table, value columns)
TABLES: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "primary": ("primary_temperature", [("temperature_c", "REAL")]),
    "controller": ("controller_telemetry", [("compressor_reported", "INTEGER"), ("defrost_reported", "INTEGER")]),
    "energy": ("energy", [("power_w", "REAL"), ("energy_wh_cumulative", "REAL")]),
    "reference": ("reference_temperature", [("boot_id", "TEXT"), ("time_synced", "INTEGER"),
                                            ("temperature_c", "REAL"), ("sensor_status", "TEXT")]),
    "alerts": ("alerts", [("alert_id", "TEXT"), ("type", "TEXT"), ("severity", "TEXT"),
                          ("detector", "TEXT"), ("reason", "TEXT")]),
}

INVALID_DDL = """
CREATE TABLE IF NOT EXISTS invalid_messages (
    id INTEGER PRIMARY KEY,
    receive_time TEXT NOT NULL,
    topic TEXT NOT NULL,
    message_type TEXT,
    reason TEXT NOT NULL,
    device_id TEXT,
    sequence INTEGER,
    payload_bytes INTEGER NOT NULL,
    payload_text TEXT,
    payload_base64 TEXT
)"""

MAX_STORED_PAYLOAD = 16384


class MessageStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self._create()

    def _create(self) -> None:
        with self.conn:
            for table, values in TABLES.values():
                cols = ", ".join(f"{n} {t}" for n, t in COMMON_COLUMNS + values)
                self.conn.execute(f"CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY, {cols}, payload_json TEXT NOT NULL)")
                self.conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_run_seq ON {table} (run_id, sequence)")
            self.conn.execute(INVALID_DDL)
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_invalid_time ON invalid_messages (receive_time)")
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def insert_valid(self, message_type: str, topic: str, receive_time: str, payload: dict[str, Any]) -> int:
        table, values = TABLES[message_type]
        names = [n for n, _ in COMMON_COLUMNS] + [n for n, _ in values] + ["payload_json"]
        row: dict[str, Any] = {"receive_time": receive_time, "topic": topic}
        for n, _ in COMMON_COLUMNS[2:] + values:
            v = payload.get(n)
            row[n] = int(v) if isinstance(v, bool) else v
        row["payload_json"] = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        with self.conn:
            cur = self.conn.execute(
                f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
                [row[n] for n in names],
            )
        return int(cur.lastrowid or 0)

    def insert_invalid(self, topic: str, receive_time: str, reason: str, payload: bytes,
                       message_type: str | None = None, device_id: str | None = None,
                       sequence: int | None = None) -> int:
        try:
            text: str | None = payload[:MAX_STORED_PAYLOAD].decode("utf-8")
            b64 = None
        except UnicodeDecodeError:
            text, b64 = None, base64.b64encode(payload[:MAX_STORED_PAYLOAD]).decode("ascii")
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO invalid_messages (receive_time, topic, message_type, reason, device_id, sequence,"
                " payload_bytes, payload_text, payload_base64) VALUES (?,?,?,?,?,?,?,?,?)",
                (receive_time, topic, message_type, reason, device_id, sequence, len(payload), text, b64),
            )
        return int(cur.lastrowid or 0)

    def counts(self) -> dict[str, int]:
        out = {t: self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t, _ in TABLES.values()}
        out["invalid_messages"] = self.conn.execute("SELECT COUNT(*) FROM invalid_messages").fetchone()[0]
        return out

    def close(self) -> None:
        self.conn.close()
