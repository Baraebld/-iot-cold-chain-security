"""Read-only export of what the Pi saw in a wall-clock window (Task 3.6 measurements), as JSON on stdout.

    ~/coldchain/venv/bin/python -m raspberry_pi.tools.edge_query --since 2026-12-01T03:00:00Z \
        --until 2026-12-01T03:30:00Z [--run-ids a b ...] [--no-messages]

Output keys:
  alerts            full alert payloads (from the alerts table) whose emitted_time (or timestamp) is in the window
  messages          [message_type, topic, run_id, sequence, timestamp, receive_time, sim_time_s] of the valid
                    simulator/attacker topics whose run_id is in --run-ids (all run_ids if omitted)
  reference         [receive_time, sequence, boot_id, timestamp, temperature_c, sensor_status] of the ESP8266
  invalid           number of invalid messages per topic
  detect_input      messages per run_id written to the detect service's input log (= what detection processed)
  detect_stats      the detect service's periodic "detection stats" log lines (queue depth, received, dropped)
  esp_connections   mosquitto journal lines about the ESP8266 client (connects, timeouts) in the window
Nothing is modified. Needs read access to the DB, the data dir and the journal (group adm).
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

from shared.config_loader import load_config

TABLES = {"primary": "primary_temperature", "controller": "controller_telemetry", "energy": "energy"}
ESP_CLIENT = "fridge01-esp8266-ref"


def _journal_time(iso: str) -> str:
    return iso.replace("T", " ").rstrip("Z")[:19]


def query(db: Path, data_dir: Path, since: str, until: str, run_ids: list[str] | None, messages: bool = True,
          journal: bool = True) -> dict[str, Any]:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
    out: dict[str, Any] = {"since": since, "until": until}
    rows = conn.execute("SELECT payload_json FROM alerts WHERE COALESCE(emitted_time, timestamp) BETWEEN ? AND ? "
                        "OR (emitted_time IS NULL AND receive_time BETWEEN ? AND ?)", (since, until, since, until))
    alerts = [json.loads(r[0]) for r in rows]
    out["alerts"] = sorted({a["alert_id"]: a for a in alerts}.values(),
                           key=lambda a: (a.get("emitted_time") or a["timestamp"], a["alert_id"]))
    out["messages"] = []
    if messages:
        for mt, table in TABLES.items():
            sql = (f"SELECT topic, run_id, sequence, timestamp, receive_time, sim_time_s FROM {table} "
                   "WHERE receive_time BETWEEN ? AND ?")
            args: list[Any] = [since, until]
            if run_ids:
                sql += f" AND run_id IN ({','.join('?' for _ in run_ids)})"
                args += run_ids
            out["messages"] += [[mt, *r] for r in conn.execute(sql, args)]
    out["reference"] = [list(r) for r in conn.execute(
        "SELECT receive_time, sequence, boot_id, timestamp, temperature_c, sensor_status FROM reference_temperature "
        "WHERE receive_time BETWEEN ? AND ? ORDER BY receive_time", (since, until))]
    out["invalid"] = dict(conn.execute("SELECT topic, COUNT(*) FROM invalid_messages WHERE receive_time BETWEEN ? "
                                       "AND ? GROUP BY topic", (since, until)).fetchall())
    conn.close()

    counts: dict[str, int] = {}
    for f in sorted(data_dir.glob("detect_input_*.jsonl")):
        day = f.stem.rsplit("_", 1)[1]
        if not (since[:10].replace("-", "") <= day <= until[:10].replace("-", "")):
            continue
        with f.open(encoding="utf-8") as fh:
            for line in fh:
                # records start with {"receive_time": "<iso>": a cheap pre-filter before parsing the JSON
                i = line.find('"receive_time"')
                head = line[i + 14:i + 50].lstrip(': "')[:24] if i >= 0 else ""
                if head and not (since[:19] <= head[:19] <= until):
                    continue
                rec = json.loads(line)
                if not (since <= rec.get("receive_time", "") <= until):
                    continue
                rid = (rec.get("payload") or {}).get("run_id") or f"<{rec.get('message_type') or 'invalid'}>"
                counts[rid] = counts.get(rid, 0) + 1
    out["detect_input"] = counts

    stats = []
    log = db.parent / "logs" / "coldchain-detect.jsonl"
    if log.exists():
        with log.open(encoding="utf-8") as fh:
            for line in fh:
                if '"detection stats"' in line or '"stopped"' in line or "fault injection" in line:
                    rec = json.loads(line)
                    if since <= rec.get("ts", "") <= until:
                        stats.append(rec)
    out["detect_stats"] = stats

    out["esp_connections"] = []
    if journal:
        try:
            j = subprocess.run(["journalctl", "-u", "mosquitto", "--since", _journal_time(since), "--until",
                                _journal_time(until), "--no-pager", "-o", "cat"], capture_output=True, text=True,
                               timeout=30).stdout
            out["esp_connections"] = [ln for ln in j.splitlines() if ESP_CLIENT in ln]
        except (OSError, subprocess.SubprocessError) as exc:
            out["esp_connections_error"] = str(exc)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--since", required=True)
    ap.add_argument("--until", required=True)
    ap.add_argument("--run-ids", nargs="*")
    ap.add_argument("--no-messages", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--data-dir")
    a = ap.parse_args(argv)
    cfg = load_config(None)
    db = Path(a.db).expanduser() if a.db else cfg.path("pi_db_path")
    data_dir = Path(a.data_dir).expanduser() if a.data_dir else db.parent / "detect"
    json.dump(query(db, data_dir, a.since, a.until, a.run_ids, not a.no_messages), sys.stdout,
              separators=(",", ":"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
