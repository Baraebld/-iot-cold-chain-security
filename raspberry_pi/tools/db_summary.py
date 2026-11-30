"""Summarise the Pi message DB, optionally for one run_id (prints JSON).

For each topic table: row count, first/last sequence, missing sequences (gaps),
duplicate sequences, and whether sequences are non-decreasing in receive order.
Also lists invalid_messages (all, or those received since --since).

    ~/coldchain/venv/bin/python -m raspberry_pi.tools.db_summary --run-id itest-001
    ~/coldchain/venv/bin/python -m raspberry_pi.tools.db_summary --invalid-since 2026-11-30T10:00:00Z
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from raspberry_pi.mqtt.storage import TABLES
from shared.config_loader import load_config


def table_summary(conn: sqlite3.Connection, table: str, run_id: str | None) -> dict[str, Any]:
    where, args = ("WHERE run_id = ?", [run_id]) if run_id else ("", [])
    rows = conn.execute(f"SELECT sequence, receive_time FROM {table} {where} ORDER BY id", args).fetchall()
    seqs = [r[0] for r in rows if r[0] is not None]
    if not seqs:
        return {"count": 0}
    seen: set[int] = set()
    dups = sorted({s for s in seqs if s in seen or seen.add(s)})  # type: ignore[func-returns-value]
    missing = sorted(set(range(min(seqs), max(seqs) + 1)) - set(seqs))
    return {
        "count": len(rows),
        "first_sequence": min(seqs),
        "last_sequence": max(seqs),
        "missing_sequences": missing[:50],
        "missing_count": len(missing),
        "duplicate_sequences": dups[:50],
        "in_order": all(b > a for a, b in zip(seqs, seqs[1:])),
        "first_receive_time": rows[0][1],
        "last_receive_time": rows[-1][1],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", help="SQLite path (default: paths.pi_db_path)")
    ap.add_argument("--run-id")
    ap.add_argument("--invalid-since", help="list invalid_messages received at/after this UTC time")
    args = ap.parse_args(argv)
    db = Path(args.db).expanduser() if args.db else load_config().path("pi_db_path")
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    out: dict[str, Any] = {"db": str(db), "run_id": args.run_id, "tables": {}}
    for mtype, (table, _) in TABLES.items():
        out["tables"][table] = table_summary(conn, table, args.run_id)
    q = "SELECT receive_time, topic, reason, payload_text FROM invalid_messages"
    params: list[Any] = []
    if args.invalid_since:
        q += " WHERE receive_time >= ?"
        params.append(args.invalid_since)
    inv = conn.execute(q + " ORDER BY id", params).fetchall()
    out["invalid_messages"] = {
        "count": len(inv),
        "rows": [{"receive_time": r[0], "topic": r[1], "reason": r[2], "payload_text": r[3]} for r in inv[-20:]],
    }
    json.dump(out, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
