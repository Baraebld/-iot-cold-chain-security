"""Synthetic spoof overlay on a REAL reference-coupled recording (Task 3.3, Defense 1 development check).

The Part 2 attack recordings contain no physical reference, so the reference comparison cannot be exercised on them.
This tool takes a reference-coupled run from the Pi DB (SIMULATED primary coupled to the PHYSICAL ESP8266/DHT11,
Task 3.2), adds a constant offset to the primary temperatures received inside [start, end] (a simulated substitute
spoof, applied offline; the recording itself is not changed) and replays primary + reference messages through the
reference_check detector of the detection config, in arrival order. Offset 0 = the unmodified recording (false
positives). Reported per offset: disagreement alerts inside / outside the spoof window and the detection latency.

    python -m raspberry_pi.tools.spoof_overlay --run-id coupled-001 --start-min 30 --duration-min 20 \\
        --offsets 0 1.5 3 4 5 -5 --out /tmp/overlay.json
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

from raspberry_pi.alerts.sink import MemoryAlertSink
from raspberry_pi.detection.engine import DetectionEngine
from raspberry_pi.detection.registry import DETECTORS, load_detection_config
from raspberry_pi.mqtt.ingestion import IngestedMessage
from shared.config_loader import load_config
from shared.timeutil import parse_iso_z, to_iso_z


def load_messages(db: Path, run_id: str) -> list[IngestedMessage]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    prim = con.execute("SELECT receive_time, topic, payload_json, ingest_seq FROM primary_temperature WHERE run_id = ?"
                       " ORDER BY receive_time, ingest_seq", (run_id,)).fetchall()
    if not prim:
        raise SystemExit(f"no primary messages for run {run_id}")
    lo, hi = prim[0][0], prim[-1][0]
    ref = con.execute("SELECT receive_time, topic, payload_json, ingest_seq FROM reference_temperature WHERE "
                      "receive_time >= ? AND receive_time <= ? ORDER BY receive_time, ingest_seq", (lo, hi)).fetchall()
    con.close()
    rows = sorted([(r[0], r[3] or 0, "primary", r) for r in prim] + [(r[0], r[3] or 0, "reference", r) for r in ref],
                  key=lambda x: (x[0], x[1]))
    return [IngestedMessage(topic=r[1], receive_time=r[0], valid=True, message_type=mt, payload=json.loads(r[2]))
            for _, _, mt, r in rows]


def overlay(msgs: list[IngestedMessage], start: str, end: str, offset: float) -> list[IngestedMessage]:
    out = []
    for m in msgs:
        if m.message_type == "primary" and start <= m.receive_time <= end and offset:
            p = dict(m.payload or {})
            p["temperature_c"] = round(float(p["temperature_c"]) + offset, 3)
            m = replace(m, payload=p)
        out.append(m)
    return out


def run_one(msgs: list[IngestedMessage], params: dict[str, Any], start: str, end: str) -> dict[str, Any]:
    sink = MemoryAlertSink()
    eng = DetectionEngine([DETECTORS["reference_check"](**params)], sink, mode="replay", session_id="overlay")
    for m in msgs:
        eng.process(m)
    al = [a.to_payload() for a in sink.alerts]
    dis = [a for a in al if a["type"] == "reference_disagreement"]
    inside = [a for a in dis if start <= a["timestamp"] <= to_iso_z(parse_iso_z(end) + timedelta(seconds=120))]
    first = inside[0]["timestamp"] if inside else None
    det = eng.slots[0].det
    return {"disagreement_inside": len(inside), "disagreement_outside": len(dis) - len(inside),
            "first_alert": first,
            "latency_s": round((parse_iso_z(first) - parse_iso_z(start)).total_seconds(), 1) if first else None,
            "max_abs_smoothed_diff_c": max((abs(a["evidence"]["difference_c"]) for a in dis), default=None),
            "other_alerts": sorted({a["type"] for a in al} - {"reference_disagreement"}),
            "comparisons": det.comparisons, "skipped_no_fresh_reference": det.skipped_no_ref,
            "skipped_reference_unavailable": det.skipped_unavailable}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--db", type=Path)
    ap.add_argument("--detection-config")
    ap.add_argument("--start-min", type=float, default=30.0, help="spoof start, minutes after the first primary")
    ap.add_argument("--duration-min", type=float, default=20.0)
    ap.add_argument("--offsets", type=float, nargs="+", default=[0.0, 1.5, 3.0, 4.0, 5.0, -5.0])
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    db = args.db or load_config().path("pi_db_path")
    params = dict(dict(load_detection_config(args.detection_config).detectors)["reference_check"])
    msgs = load_messages(db, args.run_id)
    t0 = parse_iso_z(next(m.receive_time for m in msgs if m.message_type == "primary"))
    start = to_iso_z(t0 + timedelta(minutes=args.start_min))
    end = to_iso_z(t0 + timedelta(minutes=args.start_min + args.duration_min))
    res = {"run_id": args.run_id, "data": "REAL reference-coupled recording (simulated primary + physical DHT11); "
                                          "spoof = synthetic offset added offline to primary inside the window",
           "spoof_window": [start, end], "tolerance_c": params["tolerance_c"], "params": params,
           "messages": len(msgs), "results": {}}
    for off in args.offsets:
        r = run_one(overlay(msgs, start, end, off), params, start, end)
        res["results"][f"{off:+g}"] = r
        print(f"offset {off:+5.1f} C: inside={r['disagreement_inside']} outside(FP)={r['disagreement_outside']} "
              f"latency={r['latency_s']} s max|diff|={r['max_abs_smoothed_diff_c']} other={r['other_alerts']} "
              f"comparisons={r['comparisons']}")
    if args.out:
        args.out.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
