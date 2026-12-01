"""Export PHYSICAL reference-sensor rows (ESP8266 + DHT11) received in a time window to CSV (Task 3.2).

Read-only on the DB. Reference messages carry no run_id, so they are selected by Pi receive_time.

    python -m raspberry_pi.tools.export_reference --since 2026-12-01T10:00:00Z --until 2026-12-01T12:00:00Z \\
        --out /tmp/received_reference_temperature.csv
"""

from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from pathlib import Path

from shared.config_loader import load_config

COLUMNS = ["receive_time", "device_id", "boot_id", "sequence", "timestamp", "time_synced", "temperature_c",
           "humidity_pct", "sensor_status", "consecutive_read_failures", "ingest_seq"]


def export(db: Path, since: str, until: str, out: Path) -> int:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = con.execute(f"SELECT {', '.join(COLUMNS)} FROM reference_temperature WHERE receive_time >= ? AND "
                       "receive_time <= ? ORDER BY receive_time, ingest_seq", (since, until)).fetchall()
    con.close()
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(COLUMNS)
        w.writerows(rows)
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--since", required=True)
    ap.add_argument("--until", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--db", type=Path, default=None)
    args = ap.parse_args(argv)
    db = args.db or load_config().path("pi_db_path")
    n = export(db, args.since, args.until, args.out)
    print(f"exported {n} reference row(s) -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
