"""Pull a run's received data from the Pi DB into its run folder (Task 1.3).

1. ssh: runs raspberry_pi.tools.export_run on the Pi. Rows are selected by run_id AND by
   receive_time in [started - 2 min, finished + 2 min] (from run_metadata.json), so an older
   run with the same run_id can't leak in. It waits until the Pi has stored as many messages
   as were published, or until --wait-s.
2. scp: copies received_*.csv into <run_dir>/ and writes <run_dir>/export_metadata.json.

    python -m pc.tools.export_from_pi datasets/baseline/baseline-001
    python -m pc.tools.export_from_pi --run-id baseline-001          # same, default folder
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

from shared.config_loader import REPO_ROOT
from shared.timeutil import parse_iso_z, to_iso_z, utc_now_iso

TABLE_FOR = {"primary": "primary_temperature", "controller": "controller_telemetry", "energy": "energy"}
FILES = [f"received_{t}.csv" for t in TABLE_FOR.values()] + ["received_invalid_messages.csv"]
SLACK = timedelta(minutes=2)


def ssh(host: str, command: str) -> str:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", host, command], capture_output=True, text=True,
                          check=True, timeout=300).stdout


def pull_window(run_id: str, since: str, until: str | None, local_dir: Path, host: str = "coldpi",
                done: Callable[[dict[str, Any]], bool] = lambda res: True, wait_s: float = 60) -> dict[str, Any]:
    """Export rows of `run_id` received in [since, until] on the Pi and copy the CSVs to local_dir.

    Repeats the export (every 3 s, up to wait_s) until done(summary) is true. This lets the Pi
    finish processing its queue."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", run_id):
        raise ValueError(f"unsafe run_id {run_id!r}")
    remote_dir = f"coldchain/data/exports/{run_id}"
    cmd = (f"cd ~/coldchain/app && ~/coldchain/venv/bin/python -m raspberry_pi.tools.export_run "
           f"--run-id {run_id} --since {since} --out ~/{remote_dir}" + (f" --until {until}" if until else ""))
    deadline = time.monotonic() + wait_s
    while True:
        res = json.loads(ssh(host, cmd).strip().splitlines()[-1])
        if done(res) or time.monotonic() > deadline:
            break
        time.sleep(3)
    local_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["scp", "-q", "-B", *[f"{host}:{remote_dir}/{f}" for f in FILES], str(local_dir)],
                   check=True, timeout=600)
    res.update(exported_utc_pc=utc_now_iso(), pi_host=host, files=FILES,
               filter="run_id = <run_id> AND receive_time BETWEEN since AND until (Pi clock)")
    return res


def export_run(run_dir: Path, host: str = "coldpi", wait_s: float = 60) -> dict[str, Any]:
    meta = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    since = to_iso_z(parse_iso_z(meta["started_utc"]) - SLACK)
    until = to_iso_z(parse_iso_z(meta["finished_utc"]) + SLACK) if meta.get("finished_utc") else None
    expected = {TABLE_FOR[k]: v for k, v in (meta.get("published") or {}).items()}
    res = pull_window(meta["run_id"], since, until, run_dir, host,
                      lambda r: all(r["counts"].get(t, 0) >= n for t, n in expected.items()), wait_s)
    res["expected_from_published"] = expected
    (run_dir / "export_metadata.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8", newline="\n")
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir", nargs="?")
    ap.add_argument("--run-id", help="instead of run_dir: datasets/baseline/<run_id>")
    ap.add_argument("--pi-host", default="coldpi")
    ap.add_argument("--wait-s", type=float, default=60)
    args = ap.parse_args(argv)
    if not (args.run_dir or args.run_id):
        ap.error("give run_dir or --run-id")
    run_dir = Path(args.run_dir) if args.run_dir else REPO_ROOT / "datasets" / "baseline" / args.run_id
    res = export_run(run_dir, args.pi_host, args.wait_s)
    print(f"exported {res['run_id']} -> {run_dir}")
    for t, n in res["counts"].items():
        exp = res["expected_from_published"].get(t)
        print(f"  {t:<22} {n:>8}" + (f"  (published {exp})" if exp is not None else ""))
    short = [t for t, n in res["expected_from_published"].items() if res["counts"].get(t, 0) != n]
    return 1 if short else 0


if __name__ == "__main__":
    sys.exit(main())
