"""Compare a local simulator run folder with what the Pi stored (Task 1.2 integration check).

Reads <run_dir>/published_messages.jsonl (what the PC sent) and runs
raspberry_pi.tools.db_summary on the Pi over ssh (alias `coldpi`). Then checks per topic:
received count == published count, first/last sequence match, no gaps, no duplicates,
and in order. Exit code 0 only if every check passes.

    python -m pc.tools.check_ingestion datasets/integration/itest-001
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

TABLE_FOR_TOPIC = {
    "lab/fridge01/sensors/primary": "primary_temperature",
    "lab/fridge01/ctrl/telemetry": "controller_telemetry",
    "lab/fridge01/energy": "energy",
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir")
    ap.add_argument("--pi-host", default="coldpi")
    args = ap.parse_args(argv)
    run_dir = Path(args.run_dir)
    meta = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    run_id = meta["run_id"]

    sent: Counter[str] = Counter()
    seqs: dict[str, list[int]] = {}
    with (run_dir / "published_messages.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            sent[rec["topic"]] += 1
            seqs.setdefault(rec["topic"], []).append(rec["payload"]["sequence"])

    cmd = ["ssh", "-o", "BatchMode=yes", args.pi_host,
           f"cd ~/coldchain/app && ~/coldchain/venv/bin/python -m raspberry_pi.tools.db_summary --run-id {run_id}"]
    pi = json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout)

    ok = True
    print(f"run_id {run_id}: completed={meta.get('completed')} steps={meta.get('steps')} "
          f"acked={meta.get('acknowledged_total')} unacked={meta.get('unacknowledged_total')}")
    print(f"{'topic':<32}{'published':>10}{'in Pi DB':>10}{'seq range':>14}{'gaps':>6}{'dups':>6}{'order':>7}  result")
    for topic, table in TABLE_FOR_TOPIC.items():
        s = pi["tables"][table]
        exp = sent.get(topic, 0)
        rng = f"{s.get('first_sequence', '-')}..{s.get('last_sequence', '-')}"
        checks = [
            s["count"] == exp,
            s.get("first_sequence") == (min(seqs[topic]) if exp else None),
            s.get("last_sequence") == (max(seqs[topic]) if exp else None),
            s.get("missing_count", 0) == 0,
            not s.get("duplicate_sequences"),
            s.get("in_order", True),
        ]
        good = all(checks)
        ok &= good
        print(f"{topic:<32}{exp:>10}{s['count']:>10}{rng:>14}{s.get('missing_count', 0):>6}"
              f"{len(s.get('duplicate_sequences', [])):>6}{str(s.get('in_order', '-')):>7}  {'PASS' if good else 'FAIL'}")
    print("OVERALL:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
