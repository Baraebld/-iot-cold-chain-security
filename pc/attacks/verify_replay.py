"""Verify a replay experiment (Task 2.3): replayed values vs current ground truth, and staleness in the Pi DB.

Runs the generic checks of pc.attacks.verify_attack (|reported - true| over the window, Pi DB contents ==
sent_messages.jsonl, also for messages that carry an OLD run_id) and adds a replay section:

* from the run's own logs: which capture messages were replayed and whether they are byte-identical to the
  capture (verbatim/retimed) or carry the captured value at the right capture position (refreshed); how old
  the replayed content is in SIMULATED time (current sim time - payload sim_time_s); the run_ids and
  sequences in the replayed payloads; and how many replayed messages were sent per step (burst vs paced).
* from the Pi DB: for every replayed row, its age = Pi receive_time (corrected to the PC clock) - payload
  timestamp, compared with the live rows; whether its (run_id, sequence) already existed in the DB BEFORE the
  experiment (a repeated message: the full history of that run_id is exported into received/history/<run_id>/);
  and, for the experiment's own run_id, duplicate / out-of-order sequences.

    python -m pc.attacks.verify_replay datasets/attacks/replay-retimed
    python -m pc.attacks.verify_replay datasets/attacks/replay-retimed --no-pi
"""

from __future__ import annotations

import argparse
import bisect
import csv
import json
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pc.attacks.capture import load_capture
from pc.attacks.verify_attack import ATTACK_SOURCES, SKIP_COLUMNS, _key, load_labels, load_sent, verify
from pc.tools.export_from_pi import FILES, pull_window
from shared.timeutil import parse_iso_z, to_iso_z

FAR_PAST = "0000-01-01T00:00:00Z"
PRIMARY_FILE = FILES[0]


def _rng(x: list[float]) -> dict[str, float]:
    if not x:
        return {"n": 0}
    a = np.array(x, dtype=float)
    return {"n": int(a.size), "min": float(a.min()), "median": float(np.median(a)), "max": float(a.max())}


def offline_analysis(run_dir: Path, capture_dir: Path | None = None) -> dict[str, Any]:
    meta = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    params = meta["attack"]["params"]
    variant, loop = params["variant"], params.get("loop", False)
    cap = load_capture(params["capture_id"], capture_dir)
    run_id = meta["run_id"]
    lab = next(r for r in load_labels(run_dir) if r["label"] == "attack")
    t0 = float(lab["start_sim_s"])
    prim = [r for r in load_sent(run_dir) if r["topic_name"] == "primary" and r["published"]]
    rep = [r for r in prim if r["source"] in ATTACK_SOURCES]
    live = [r for r in prim if r["source"] == "simulator"]
    texts = [c["payload_text"] for c in cap.records]
    vals = [json.loads(t)["temperature_c"] for t in texts]
    sims = [json.loads(t)["sim_time_s"] for t in texts]
    offsets = [s - sims[0] for s in sims]
    period = offsets[-1] + float(cap.meta.get("interval_sim_s") or 0)

    if variant == "refreshed":
        def idx(rel: float) -> int:
            rel = rel % period if loop else rel
            return max(0, bisect.bisect_right(offsets, rel + 1e-9) - 1)
        matches = sum(1 for r in rep if r["payload"]["temperature_c"] == vals[idx(r["sim_time_s"] - t0)])
        match_kind = "captured value at the capture position"
    else:
        wire = [json.dumps(r["payload"], separators=(",", ":")) for r in rep]
        expect = [texts[i % len(texts)] for i in range(len(wire))]
        matches = sum(1 for a, b in zip(wire, expect) if a == b)
        match_kind = "byte-identical to the capture, in capture order"
    per_step = Counter(r["step"] for r in rep)
    live_seq = [r["payload"]["sequence"] for r in live if r["attack_active"]]
    rep_seq = [r["payload"]["sequence"] for r in rep]
    return {
        "variant": variant, "capture_id": cap.capture_id, "capture_sha256": cap.meta["sha256"],
        "capture_source": cap.meta.get("source"), "replay_window_sim_s": [t0, float(lab["end_sim_s"])],
        "replayed_messages": len(rep),
        "content_matches_capture": {"matched": matches, "of": len(rep), "kind": match_kind},
        "run_ids_in_replayed_payloads": dict(Counter(r["payload"]["run_id"] for r in rep)),
        "experiment_run_id": run_id,
        # sim_time_s inside the replayed payloads vs the simulator's current sim time when they were sent
        # (a verbatim/retimed replay carries the capture's sim times; refreshed carries the current one)
        "payload_sim_time_s": _rng([r["payload"]["sim_time_s"] for r in rep]),
        "current_sim_time_s_at_send": _rng([r["sim_time_s"] for r in rep]),
        "payload_sim_time_equals_current": sum(1 for r in rep if r["payload"]["sim_time_s"] == r["sim_time_s"]),
        "replayed_sequences": _rng(rep_seq),
        "device_live_sequences_in_window": _rng(live_seq),
        "replayed_sequences_equal_capture_original": sum(
            1 for r, i in zip(rep, range(len(rep))) if variant != "refreshed"
            and r["payload"]["sequence"] == cap.records[i % len(texts)]["original_sequence"]),
        "messages_per_step": {"steps_with_replay": len(per_step), "max": max(per_step.values(), default=0)},
    }


def _rows(d: Path) -> list[dict[str, str]]:
    p = d / PRIMARY_FILE
    if not p.exists():
        return []
    with p.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def pi_analysis(run_dir: Path, pi: dict[str, Any], host: str) -> dict[str, Any]:
    meta = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    run_id = meta["run_id"]
    off = pi["clock_offset_used_s"]
    start_pi = parse_iso_z(meta["started_utc"]) + timedelta(seconds=off)
    rx = run_dir / "received"
    rows = _rows(rx) + [r for d in sorted((rx / "foreign").glob("*")) for r in _rows(d)]
    sent = [r for r in load_sent(run_dir) if r["published"] and r["topic_name"] == "primary"]
    rep_keys = {_key(r["topic"], r["payload"]) for r in sent if r["source"] in ATTACK_SOURCES}
    live_keys = {_key(r["topic"], r["payload"]) for r in sent if r["source"] == "simulator"}

    def age_h(row: dict[str, str]) -> float:
        recv_pc = parse_iso_z(row["receive_time"]) - timedelta(seconds=off)
        return (recv_pc - parse_iso_z(row["timestamp"])).total_seconds() / 3600

    def key(row: dict[str, str]) -> tuple[Any, ...]:
        return _key(row["topic"], {k: v for k, v in row.items() if k not in SKIP_COLUMNS})

    rep_rows = [r for r in rows if key(r) in rep_keys]
    live_rows = [r for r in rows if key(r) in live_keys]
    # repeated: (run_id, sequence) already received before this experiment started (full history export)
    repeated, history = 0, {}
    for rid in sorted({r["run_id"] for r in rep_rows} - {run_id}):
        d = rx / "history" / rid
        res = pull_window(rid, FAR_PAST, pi["until_pi"], d, host)
        before = {int(r["sequence"]) for r in _rows(d) if parse_iso_z(r["receive_time"]) < start_pi}
        n = sum(1 for r in rep_rows if r["run_id"] == rid and int(r["sequence"]) in before)
        history[rid] = {"rows_before_experiment": len(before), "replayed_rows_repeating_them": n,
                        "export_counts": res["counts"]}
        repeated += n
    own = [r for r in rows if r["run_id"] == run_id]
    own_seq = [int(r["sequence"]) for r in own]
    recv = sorted(parse_iso_z(r["receive_time"]) for r in rep_rows)
    return {
        "replayed_rows_in_pi_db": len(rep_rows),
        "replayed_age_h": _rng([age_h(r) for r in rep_rows]),
        "live_age_s": {k: (v * 3600 if k != "n" else v) for k, v in _rng([age_h(r) for r in live_rows]).items()},
        "replayed_run_ids": dict(Counter(r["run_id"] for r in rep_rows)),
        "replayed_rows_repeating_earlier_db_rows": repeated, "history": history,
        "replayed_receive_span_s": (recv[-1] - recv[0]).total_seconds() if recv else None,
        "replayed_timestamps_utc": [min((r["timestamp"] for r in rep_rows), default=None),
                                    max((r["timestamp"] for r in rep_rows), default=None)],
        "own_run_id_rows": len(own),
        "own_run_id_duplicate_sequences": len(own_seq) - len(set(own_seq)),
        "own_run_id_in_order": own_seq == sorted(own_seq),
    }


def replay_extra(run_dir: Path, pi: dict[str, Any] | None, host: str) -> dict[str, Any]:
    a = offline_analysis(run_dir)
    out: dict[str, Any] = {"offline": a}
    m = a["content_matches_capture"]
    s = (f"replay {a['variant']} of {a['capture_id']}: {m['matched']}/{m['of']} {m['kind']}; run_id(s) "
         f"{','.join(a['run_ids_in_replayed_payloads'])}; payload sim_time_s {a['payload_sim_time_s'].get('min', 0):.0f}-"
         f"{a['payload_sim_time_s'].get('max', 0):.0f} sent at sim {a['current_sim_time_s_at_send'].get('min', 0):.0f}-"
         f"{a['current_sim_time_s_at_send'].get('max', 0):.0f}; up to {a['messages_per_step']['max']} msg/step")
    if pi is not None:
        p = pi_analysis(run_dir, pi, host)
        out["pi_db"] = p
        ag = p["replayed_age_h"]
        s += (f"; Pi DB: {p['replayed_rows_in_pi_db']} replayed rows, timestamp age {ag.get('min', 0):.2f}-"
              f"{ag.get('max', 0):.2f} h (live {p['live_age_s'].get('median', 0):.2f} s), "
              f"{p['replayed_rows_repeating_earlier_db_rows']} repeat earlier (run_id, sequence) rows, "
              f"own run_id: {p['own_run_id_duplicate_sequences']} duplicate seq, in order {p['own_run_id_in_order']}")
    out["summary"] = s
    return out


def verify_replay(run_dir: Path, host: str = "coldpi", with_pi: bool = True) -> dict[str, Any]:
    return verify(run_dir, host, with_pi, extra=replay_extra)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir")
    ap.add_argument("--pi-host", default="coldpi")
    ap.add_argument("--no-pi", action="store_true")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    out = verify_replay(Path(args.run_dir), args.pi_host, not args.no_pi)
    print(out["summary"])
    return 0 if out["pi_db"] is None or out["pi_db"]["match"] else 1


if __name__ == "__main__":
    sys.exit(main())
