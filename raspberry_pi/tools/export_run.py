"""Export one run's received messages from the Pi DB to CSV (runs ON THE PI; read-only DB access).

Writes <out>/received_<table>.csv for the 3 simulator tables (rows WHERE run_id = ? and
receive_time in [since, until]), plus received_invalid_messages.csv (every invalid message
received in that window, whatever its topic), and prints a JSON summary to stdout.
payload_json is not exported: the schema forbids extra fields, so the value columns hold the
complete payload.

    ~/coldchain/venv/bin/python -m raspberry_pi.tools.export_run --run-id baseline-001 \
        --since 2026-11-30T00:00:00Z --until 2026-11-30T01:00:00Z --out ~/coldchain/data/exports/baseline-001
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

from raspberry_pi.mqtt.storage import COMMON_COLUMNS, TABLES
from shared.config_loader import load_config
from shared.timeutil import utc_now_iso

EXPORTED_TYPES = ("primary", "controller", "energy")
INVALID_COLUMNS = ["id", "receive_time", "topic", "message_type", "reason", "device_id", "sequence",
                   "payload_bytes", "payload_text", "payload_base64"]
FAR_PAST, FAR_FUTURE = "0000-01-01T00:00:00Z", "9999-12-31T23:59:59Z"


def export(conn: sqlite3.Connection, run_id: str, out: Path, since: str | None, until: str | None) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    lo, hi = since or FAR_PAST, until or FAR_FUTURE
    counts: dict[str, int] = {}
    for mtype in EXPORTED_TYPES:
        table, values = TABLES[mtype]
        cols = ["id"] + [n for n, _ in COMMON_COLUMNS] + [n for n, _ in values]
        rows = conn.execute(
            f"SELECT {', '.join(cols)} FROM {table} WHERE run_id = ? AND receive_time BETWEEN ? AND ? ORDER BY id",
            (run_id, lo, hi)).fetchall()
        counts[table] = _write(out / f"received_{table}.csv", cols, rows)
    inv = conn.execute(f"SELECT {', '.join(INVALID_COLUMNS)} FROM invalid_messages WHERE receive_time BETWEEN ? AND ? "
                       "ORDER BY id", (lo, hi)).fetchall()
    counts["invalid_messages"] = _write(out / "received_invalid_messages.csv", INVALID_COLUMNS, inv)
    return {"run_id": run_id, "since": since, "until": until, "counts": counts, "exported_utc_pi": utc_now_iso(),
            "out_dir": str(out)}


def _write(path: Path, cols: list[str], rows: list[tuple[Any, ...]]) -> int:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(cols)
        w.writerows(rows)
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--since", help="UTC ISO-8601 Z lower bound on receive_time")
    ap.add_argument("--until", help="UTC ISO-8601 Z upper bound on receive_time")
    ap.add_argument("--out", required=True)
    ap.add_argument("--db", help="SQLite path (default: paths.pi_db_path)")
    args = ap.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", args.run_id):
        print(f"invalid run_id {args.run_id!r}", file=sys.stderr)
        return 2
    db = Path(args.db).expanduser() if args.db else load_config().path("pi_db_path")
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    res = export(conn, args.run_id, Path(args.out).expanduser(), args.since, args.until)
    res["db"] = str(db)
    print(json.dumps(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
