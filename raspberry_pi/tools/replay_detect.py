"""Replay recorded messages through the detectors offline, as fast as possible (Task 3.1; used by 3.7).

Sources (exactly one):
  --input FILE ...   detect-service input log(s) <data>/detect/detect_input_YYYYMMDD.jsonl: the exact messages
                     the live engine processed, in its order -> alerts IDENTICAL to live
  --raw FILE ...     ingest raw log(s) <data>/raw/mqtt_raw_YYYYMMDD.jsonl (receive times of the ingest service)
  --db PATH          SQLite DB of the ingest service, all tables, in arrival order (receive_time, ingest_seq)
Filters: --run-id (repeatable; messages of these run_ids only), --since / --until (receive_time, UTC Z).
The same DetectionEngine and detector config as the live service are used (mode "replay"); the input is
processed in order without any waiting.

  --compare-db PATH  compare the replayed alerts of the selected run_ids with the live alerts stored in that DB
                     (all alert fields except alert_id, emitted_time and mode); exit 1 if they differ
  --out FILE         write the replayed alerts as JSONL

Examples on the Pi:
    python -m raspberry_pi.tools.replay_detect --input ~/coldchain/data/detect/detect_input_*.jsonl \\
        --run-id control-001 --compare-db ~/coldchain/data/coldchain.db
    python -m raspberry_pi.tools.replay_detect --db ~/coldchain/data/coldchain.db --run-id control-001
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from raspberry_pi.alerts.schema import comparable_payload
from raspberry_pi.alerts.sink import MemoryAlertSink
from raspberry_pi.detection.engine import DetectionEngine
from raspberry_pi.detection.registry import load_detection_config
from raspberry_pi.mqtt.ingestion import IngestedMessage
from raspberry_pi.mqtt.storage import TABLES
from shared.config_loader import load_config


def from_input_log(paths: Iterable[Path]) -> Iterator[IngestedMessage]:
    for p in paths:
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    yield IngestedMessage.from_record(json.loads(line))


def from_raw_log(paths: Iterable[Path], type_for_topic: dict[str, str]) -> Iterator[IngestedMessage]:
    for p in paths:
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                r = json.loads(line)
                payload = r.get("payload")
                yield IngestedMessage(topic=r["topic"], receive_time=r["receive_time"], valid=bool(r.get("valid")),
                                      message_type=r.get("message_type", type_for_topic.get(r["topic"])),
                                      payload=payload if isinstance(payload, dict) else None,
                                      reason=r.get("invalid_reason") or r.get("error"),
                                      payload_bytes=int(r.get("payload_bytes") or 0))


def from_db(db: Path, run_ids: list[str] | None, since: str | None, until: str | None) -> Iterator[IngestedMessage]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows: list[tuple[Any, ...]] = []
    order = {t: i for i, (t, _) in enumerate(TABLES.values())}
    for mtype, (table, _) in TABLES.items():
        if mtype == "alerts":
            continue
        q, args = f"SELECT receive_time, topic, payload_json, ingest_seq FROM {table} WHERE 1=1", []
        if run_ids:
            q += f" AND run_id IN ({','.join('?' for _ in run_ids)})"
            args += run_ids
        if since:
            q += " AND receive_time >= ?"
            args.append(since)
        if until:
            q += " AND receive_time <= ?"
            args.append(until)
        for rt, topic, pj, iseq in con.execute(q, args):
            rows.append((rt, iseq or 0, order[table], topic, mtype, True, json.loads(pj), None))
    q, args = ("SELECT receive_time, topic, payload_text, ingest_seq, message_type, reason FROM invalid_messages "
               "WHERE 1=1", [])
    if since:
        q += " AND receive_time >= ?"
        args.append(since)
    if until:
        q += " AND receive_time <= ?"
        args.append(until)
    for rt, topic, text, iseq, mtype, reason in con.execute(q, args):
        try:
            obj = json.loads(text) if text else None
        except json.JSONDecodeError:
            obj = None
        obj = obj if isinstance(obj, dict) else None
        if run_ids and (obj or {}).get("run_id") not in run_ids:
            continue
        rows.append((rt, iseq or 0, len(order), topic, mtype, False, obj, reason))
    con.close()
    # receive_time (ms), then the ingest service's arrival order; rows from before ingest_seq existed fall back to
    # table order (primary, controller, energy), which can differ from the true arrival order within one ms
    rows.sort(key=lambda r: (r[0], r[1], r[2]))
    for rt, _, _, topic, mtype, valid, obj, reason in rows:
        yield IngestedMessage(topic=topic, receive_time=rt, valid=valid, message_type=mtype, payload=obj, reason=reason)


def live_alerts(db: Path, run_ids: list[str] | None, detectors: set[str] | None = None) -> list[dict[str, Any]]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    out = []
    for (pj,) in con.execute("SELECT payload_json FROM alerts ORDER BY id"):
        a = json.loads(pj)
        if a.get("mode") != "live" or (run_ids and a.get("run_id") not in run_ids):
            continue
        if detectors is not None and a.get("detector") not in detectors:
            continue
        out.append(a)
    con.close()
    return out


def _key(a: dict[str, Any]) -> tuple[Any, ...]:
    return (a.get("run_id") or "", a.get("detector"), a.get("sequence"))


def compare(replayed: list[dict[str, Any]], live: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    """Same alerts per run_id, field by field (except alert_id, emitted_time, mode)."""
    r = sorted((comparable_payload(a) for a in replayed), key=_key)
    lv = sorted((comparable_payload(a) for a in live), key=_key)
    lines = [f"replayed {len(r)} alert(s), live {len(lv)} alert(s)"]
    if r == lv:
        return True, lines
    for i, (x, y) in enumerate(zip(r, lv)):
        if x != y:
            diff = sorted(k for k in set(x) | set(y) if x.get(k) != y.get(k))
            lines.append(f"first difference at #{i} ({_key(x)}): fields {diff}")
            break
    else:
        lines.append("one list is a prefix of the other")
    return False, lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", nargs="+", type=Path, help="detect input log(s) (identical to live)")
    src.add_argument("--raw", nargs="+", type=Path, help="ingest raw JSONL log(s)")
    src.add_argument("--db", type=Path, help="ingest SQLite DB")
    ap.add_argument("--run-id", action="append", help="only these run_ids (repeatable)")
    ap.add_argument("--since")
    ap.add_argument("--until")
    ap.add_argument("--config")
    ap.add_argument("--detection-config")
    ap.add_argument("--with-crash-test", action="store_true", help="add the crash_test detector (isolation demo)")
    ap.add_argument("--out", type=Path, help="write replayed alerts as JSONL")
    ap.add_argument("--compare-db", type=Path, help="compare with the live alerts stored in this DB")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    dcfg = load_detection_config(args.detection_config)
    run_ids = args.run_id
    if args.input:
        msgs: Iterable[IngestedMessage] = from_input_log(sorted(args.input))
    elif args.raw:
        types = {cfg.topic(k): k for k in ("primary", "controller", "energy", "reference", "alerts")}
        msgs = from_raw_log(sorted(args.raw), types)
    else:
        msgs = from_db(args.db, run_ids, args.since, args.until)

    sink = MemoryAlertSink()
    extra = (("crash_test", {"every_n": 100}),) if args.with_crash_test else ()
    engine = DetectionEngine(dcfg.build(extra), sink, mode="replay", max_errors=dcfg.max_errors_per_detector,
                             session_id="replay")
    t0 = time.perf_counter()
    n = 0
    for m in msgs:
        if run_ids and m.run_id not in run_ids:
            continue
        if args.since and m.receive_time < args.since or args.until and m.receive_time > args.until:
            continue
        engine.process(m)
        n += 1
    dt = time.perf_counter() - t0
    alerts = [a.to_payload() for a in sink.alerts]
    by_type: dict[str, int] = {}
    for a in alerts:
        by_type[f"{a['detector']}/{a['type']}"] = by_type.get(f"{a['detector']}/{a['type']}", 0) + 1
    print(f"replayed {n} messages in {dt:.3f} s ({n / dt if dt else 0:.0f} msg/s): {len(alerts)} alert(s) {by_type}")
    if not args.quiet:
        for a in alerts[:20]:
            print(f"  {a['timestamp']} {a['severity']:8s} {a['detector']}/{a['type']} run={a['run_id']} "
                  f"seq={a['sequence']}: {a['reason']}")
        if len(alerts) > 20:
            print(f"  ... {len(alerts) - 20} more")
    if args.out:
        args.out.write_text("".join(json.dumps(a, sort_keys=True) + "\n" for a in alerts), encoding="utf-8",
                            newline="\n")
        print(f"alerts -> {args.out}")
    if args.compare_db:
        names = {s.det.name for s in engine.slots} | {"engine"}
        live = live_alerts(args.compare_db, run_ids, names)
        ok, lines = compare(alerts, live)
        print("compare with live: " + ("IDENTICAL" if ok else "DIFFERENT") + " - " + "; ".join(lines))
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
