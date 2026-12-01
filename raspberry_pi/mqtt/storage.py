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

SCHEMA_VERSION = 5  # 2: unique alert_id; 3: ingest_seq arrival order (Task 3.1); 4: DHT11 reference columns (3.2);
                    # 5: alerts.experiment_id / emitted_time / evidence (Task 3.6)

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
                                            ("temperature_c", "REAL"), ("sensor_status", "TEXT"),
                                            ("humidity_pct", "REAL"), ("consecutive_read_failures", "INTEGER")]),
    "alerts": ("alerts", [("alert_id", "TEXT"), ("type", "TEXT"), ("severity", "TEXT"),
                          ("detector", "TEXT"), ("reason", "TEXT"), ("experiment_id", "TEXT"),
                          ("emitted_time", "TEXT"), ("evidence", "TEXT")]),  # evidence: JSON text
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
        # check_same_thread=False: the services open the store in the main thread and write from one worker
        # thread; timeout: the ingest and detect services both write (alerts), WAL lets them wait, not fail
        self.conn = sqlite3.connect(str(path), timeout=10.0, check_same_thread=False)
        self.conn.execute("PRAGMA busy_timeout=10000")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self._create()

    def _create(self) -> None:
        with self.conn:
            for table, values in TABLES.values():
                cols = ", ".join(f"{n} {t}" for n, t in COMMON_COLUMNS + values)
                self.conn.execute(f"CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY, {cols}, payload_json TEXT NOT NULL)")
                self.conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_run_seq ON {table} (run_id, sequence)")
            # an alert reaches the DB twice: stored by the detect service and received again over MQTT by the
            # ingest service; the unique alert_id keeps one row (INSERT OR IGNORE)
            self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_alerts_alert_id ON alerts (alert_id)")
            self.conn.execute(INVALID_DDL)
            # ingest_seq: arrival order inside the ingest service (receive_time has ms resolution, so messages of
            # different topics can tie); an offline replay from the DB sorts by (receive_time, ingest_seq)
            for table in [t for t, _ in TABLES.values()] + ["invalid_messages"]:
                cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
                if "ingest_seq" not in cols:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN ingest_seq INTEGER")
            # value columns added after a table was first created (v4: DHT11 humidity / read failures)
            for table, values in TABLES.values():
                cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
                for name, typ in values:
                    if name not in cols:
                        self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_invalid_time ON invalid_messages (receive_time)")
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def insert_valid(self, message_type: str, topic: str, receive_time: str, payload: dict[str, Any],
                     ingest_seq: int | None = None) -> int:
        table, values = TABLES[message_type]
        names = [n for n, _ in COMMON_COLUMNS] + [n for n, _ in values] + ["payload_json", "ingest_seq"]
        row: dict[str, Any] = {"receive_time": receive_time, "topic": topic}
        for n, _ in COMMON_COLUMNS[2:] + values:
            v = payload.get(n)
            row[n] = int(v) if isinstance(v, bool) else (
                json.dumps(v, separators=(",", ":"), ensure_ascii=False) if isinstance(v, (dict, list)) else v)
        row["payload_json"] = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        row["ingest_seq"] = ingest_seq
        with self.conn:
            cur = self.conn.execute(
                f"INSERT {'OR IGNORE ' if message_type == 'alerts' else ''}INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
                [row[n] for n in names],
            )
        return int(cur.lastrowid or 0)

    def insert_invalid(self, topic: str, receive_time: str, reason: str, payload: bytes,
                       message_type: str | None = None, device_id: str | None = None,
                       sequence: int | None = None, ingest_seq: int | None = None) -> int:
        try:
            text: str | None = payload[:MAX_STORED_PAYLOAD].decode("utf-8")
            b64 = None
        except UnicodeDecodeError:
            text, b64 = None, base64.b64encode(payload[:MAX_STORED_PAYLOAD]).decode("ascii")
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO invalid_messages (receive_time, topic, message_type, reason, device_id, sequence,"
                " payload_bytes, payload_text, payload_base64, ingest_seq) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (receive_time, topic, message_type, reason, device_id, sequence, len(payload), text, b64, ingest_seq),
            )
        return int(cur.lastrowid or 0)

    def counts(self) -> dict[str, int]:
        out = {t: self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t, _ in TABLES.values()}
        out["invalid_messages"] = self.conn.execute("SELECT COUNT(*) FROM invalid_messages").fetchone()[0]
        return out

    def close(self) -> None:
        self.conn.close()
