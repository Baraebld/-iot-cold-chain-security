"""Check that two runs reproduce the same simulation: ground_truth.csv identical except wall_time.

    python -m pc.tools.compare_ground_truth datasets/baseline/baseline-001 datasets/repro/repro-001
    python -m pc.tools.compare_ground_truth datasets/baseline/baseline-001 datasets/attacks/control-001 --reported

Compares all model columns (step, sim_time_s, true/measured temperature, states, power, energy)
exactly, row by row. If one run is shorter, only the common prefix is compared and that is reported.

--reported also compares what the legitimate device published, per topic, in order: every payload
field except `timestamp` (wall clock) and `run_id` must be equal (so sequence, sim_time_s and values).
Sources: a baseline run's published_messages.jsonl, or an attack experiment's sent_messages.jsonl
(messages with source "simulator"; attacker messages are counted and listed separately).
Exit code 0 = identical.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

IGNORED_PAYLOAD_FIELDS = ("timestamp", "run_id")


REPORTED_PREFIX = "reported_"  # attack runs (Task 2.4+) add reported values next to the actual ones


def header(run_dir: Path) -> list[str]:
    with (run_dir / "ground_truth.csv").open(encoding="utf-8", newline="") as fh:
        return next(csv.reader(fh))


def rows(run_dir: Path, drop_reported: bool = False) -> list[list[str]]:
    with (run_dir / "ground_truth.csv").open(encoding="utf-8", newline="") as fh:
        r = csv.reader(fh)
        header = next(r)
        keep = [i for i, h in enumerate(header)
                if h != "wall_time" and not (drop_reported and h.startswith(REPORTED_PREFIX))]
        return [[header[i] for i in keep]] + [[row[i] for i in keep] for row in r]


def compare_ground_truth(a_dir: Path, b_dir: Path) -> tuple[bool, str]:
    # reported_* columns are compared when both runs have them; a run without them (baseline, older attack
    # runs) is compared on the model columns only
    drop = header(a_dir) != header(b_dir)
    a, b = rows(a_dir, drop), rows(b_dir, drop)
    if a[0] != b[0]:
        return False, f"DIFFERENT columns: {a[0]} vs {b[0]}"
    n = min(len(a), len(b)) - 1
    for i in range(1, n + 1):
        if a[i] != b[i]:
            return False, f"DIFFERENT at step {a[i][0]}:\n  {a[i]}\n  {b[i]}"
    note = "" if len(a) == len(b) else f" (common prefix only: {len(a) - 1} vs {len(b) - 1} steps)"
    cols = "model columns only (reported_* not in both runs)" if drop else "all columns except wall_time"
    return True, f"IDENTICAL ground truth for {n} steps, {cols}{note}"


def reported_streams(run_dir: Path) -> tuple[dict[str, list[dict[str, Any]]], Counter[str]]:
    """topic -> legitimate payloads in publish order (ignored fields removed); plus other-source counts."""
    streams: dict[str, list[dict[str, Any]]] = {}
    others: Counter[str] = Counter()
    sent = run_dir / "sent_messages.jsonl"
    path = sent if sent.exists() else run_dir / "published_messages.jsonl"
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            src = rec.get("source", "simulator")
            if src != "simulator" or not rec.get("published", True):
                others[f"{src}{'' if rec.get('published', True) else ' (dropped)'}"] += 1
                continue
            p = {k: v for k, v in rec["payload"].items() if k not in IGNORED_PAYLOAD_FIELDS}
            streams.setdefault(rec["topic"], []).append(p)
    return streams, others


def compare_reported(a_dir: Path, b_dir: Path) -> tuple[bool, list[str]]:
    (sa, oa), (sb, ob) = reported_streams(a_dir), reported_streams(b_dir)
    out, ok = [], True
    for topic in sorted(set(sa) | set(sb)):
        xa, xb = sa.get(topic, []), sb.get(topic, [])
        n = min(len(xa), len(xb))
        diff = next((i for i in range(n) if xa[i] != xb[i]), None)
        if diff is not None:
            ok = False
            out.append(f"{topic}: DIFFERENT at message {diff + 1}:\n  {xa[diff]}\n  {xb[diff]}")
        else:
            note = "" if len(xa) == len(xb) else f" (common prefix: {len(xa)} vs {len(xb)})"
            out.append(f"{topic}: IDENTICAL {n} legitimate payloads (all fields except {', '.join(IGNORED_PAYLOAD_FIELDS)}){note}")
    for name, o in (("A", oa), ("B", ob)):
        out.append(f"non-simulator messages in {name}: {dict(o) if o else 0}")
    return ok, out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_a")
    ap.add_argument("run_b")
    ap.add_argument("--reported", action="store_true", help="also compare the legitimate published payloads")
    args = ap.parse_args(argv)
    a, b = Path(args.run_a), Path(args.run_b)
    ok, msg = compare_ground_truth(a, b)
    print(msg)
    if args.reported:
        ok_r, lines = compare_reported(a, b)
        print("\n".join(lines))
        ok = ok and ok_r
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
