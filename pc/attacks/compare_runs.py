"""Check that two runs of the same attack experiment (same config + seed) gave identical results.

    python -m pc.attacks.compare_runs datasets/attacks/spoof-offset-sub datasets/attacks/repeats/spoof-offset-sub.r2

Compared exactly:
* ground_truth.csv: all model columns (wall_time excluded)
* sent_messages.jsonl: every record in order, simulator AND attacker, published and dropped. Excluded are
  the wall clock (payload timestamp, wall_time), run_id (differs by design), and publish_rc
* labels.csv: all columns except run_id and the wall-clock columns
* attack_verification.json: the measured effect (if both runs were verified)
Exit code 0 = identical.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

from pc.tools.compare_ground_truth import compare_ground_truth

WALL_RECORD_FIELDS = {"publish_rc", "wall_time"}
WALL_PAYLOAD_FIELDS = {"timestamp", "run_id"}
WALL_LABEL_FIELDS = {"run_id", "start_wall_utc", "end_wall_utc"}


def _sent(run_dir: Path) -> list[dict[str, Any]]:
    out = []
    with (run_dir / "sent_messages.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            r = {k: v for k, v in json.loads(line).items() if k not in WALL_RECORD_FIELDS}
            if r.get("payload"):
                r["payload"] = {k: v for k, v in r["payload"].items() if k not in WALL_PAYLOAD_FIELDS}
            out.append(r)
    return out


def _labels(run_dir: Path) -> list[dict[str, str]]:
    with (run_dir / "labels.csv").open(encoding="utf-8", newline="") as fh:
        return [{k: v for k, v in r.items() if k not in WALL_LABEL_FIELDS} for r in csv.DictReader(fh)]


def _effect(run_dir: Path) -> dict[str, Any] | None:
    p = run_dir / "attack_verification.json"
    if not p.exists():
        return None
    e = json.loads(p.read_text(encoding="utf-8"))["effect"]
    for f in e.get("scenario_faults", []):
        for k in WALL_LABEL_FIELDS:
            f.pop(k, None)
    return e


def compare(a: Path, b: Path) -> tuple[bool, list[str]]:
    lines: list[str] = []
    ok, msg = compare_ground_truth(a, b)
    lines.append(msg)
    sa, sb = _sent(a), _sent(b)
    diff = next((i for i in range(min(len(sa), len(sb))) if sa[i] != sb[i]), None)
    if diff is not None or len(sa) != len(sb):
        ok = False
        lines.append(f"sent_messages DIFFERENT ({len(sa)} vs {len(sb)} records)"
                     + (f" at record {diff + 1}:\n  {sa[diff]}\n  {sb[diff]}" if diff is not None else ""))
    else:
        lines.append(f"sent_messages IDENTICAL: {len(sa)} records (all fields except wall clock, run_id, publish_rc)")
    la, lb = _labels(a), _labels(b)
    if la != lb:
        ok = False
        lines.append(f"labels DIFFERENT:\n  {la}\n  {lb}")
    else:
        lines.append(f"labels IDENTICAL: {len(la)} rows (sim-time columns)")
    ea, eb = _effect(a), _effect(b)
    if ea is not None and eb is not None:
        if ea != eb:
            ok = False
            lines.append("measured effect DIFFERENT")
        else:
            lines.append("measured effect IDENTICAL")
    return ok, lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_a")
    ap.add_argument("run_b")
    args = ap.parse_args(argv)
    ok, lines = compare(Path(args.run_a), Path(args.run_b))
    print("\n".join(lines))
    print("RESULT:", "IDENTICAL" if ok else "DIFFERENT")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
