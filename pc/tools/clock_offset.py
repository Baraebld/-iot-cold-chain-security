"""Measure the clock offset between the Pi and the PC (NTP-style, over one open ssh channel).

A tiny echo loop runs on the Pi (`python3`, standard library only). The PC sends N requests and
records t0 (send) and t1 (reply). The Pi answers with its own time.time(). For each sample,
offset = t_pi - (t0 + t1) / 2, with an uncertainty of +/- RTT/2. The sample with the smallest RTT is used.

offset_pi_minus_pc_s > 0 means the Pi clock is ahead of the PC clock. Latency correction:
    true latency = receive_time(Pi clock) - timestamp(PC clock) - offset_pi_minus_pc_s

    python -m pc.tools.clock_offset                 # prints JSON
    python -m pc.tools.clock_offset --out run_dir/clock_offset_before.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from shared.timeutil import utc_now_iso

REMOTE = "python3 -u -c \"import sys,time\nfor l in sys.stdin: print(repr(time.time()), flush=True)\""


def measure(host: str = "coldpi", samples: int = 30) -> dict[str, Any]:
    proc = subprocess.Popen(["ssh", "-o", "BatchMode=yes", host, REMOTE], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True, bufsize=1)
    assert proc.stdin and proc.stdout
    rows: list[tuple[float, float]] = []  # (rtt, offset)
    try:
        for _ in range(samples + 3):
            t0 = time.time()
            proc.stdin.write("x\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            t1 = time.time()
            if not line:
                raise RuntimeError("no reply from Pi (ssh failed?)")
            rows.append((t1 - t0, float(line) - (t0 + t1) / 2))
            time.sleep(0.02)
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)
    rows = rows[3:]  # the first round trips include ssh/python start-up effects
    rtt, off = min(rows)
    return {
        "measured_utc_pc": utc_now_iso(),
        "host": host,
        "samples": len(rows),
        "offset_pi_minus_pc_s": round(off, 6),
        "uncertainty_s": round(rtt / 2, 6),
        "rtt_min_ms": round(rtt * 1000, 3),
        "rtt_median_ms": round(sorted(r for r, _ in rows)[len(rows) // 2] * 1000, 3),
        "method": "min-RTT echo over one ssh channel; offset = t_pi - (t0+t1)/2",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default="coldpi")
    ap.add_argument("--samples", type=int, default=30)
    ap.add_argument("--out", help="also write the JSON to this file")
    args = ap.parse_args(argv)
    res = measure(args.host, args.samples)
    text = json.dumps(res, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
