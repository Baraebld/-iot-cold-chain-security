"""Collect the registered baseline runs (Task 1.3) from datasets/baseline/index.csv.

For each run (in index order; existing complete runs are skipped):
  1. clock offset Pi-PC (before)    pc/tools/clock_offset.py
  2. simulator + MQTT publishing    pc/simulation/run_simulator.py (subprocess)
  3. clock offset Pi-PC (after)     -> <run_dir>/clock_offset.json
  4. export from the Pi DB          pc/tools/export_from_pi.py -> <run_dir>/received_*.csv

The index row must agree with its config file (seed, initial and ambient temperature); otherwise
the run is refused.

    python -m pc.tools.run_baseline                     # all runs in the index
    python -m pc.tools.run_baseline --only baseline-001
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from pc.simulation.params import load_simulation_params
from pc.tools.clock_offset import measure
from pc.tools.export_from_pi import export_run
from shared.config_loader import REPO_ROOT, ConfigError

DEFAULT_INDEX = REPO_ROOT / "datasets" / "baseline" / "index.csv"
SPLITS = ("development", "evaluation")


@dataclass(frozen=True)
class PlannedRun:
    run_id: str
    split: str
    config: Path
    duration: str
    speedup: float
    seed: int
    initial_temperature_c: float
    ambient_temperature_c: float
    description: str


def load_index(path: Path = DEFAULT_INDEX, repo: Path = REPO_ROOT) -> list[PlannedRun]:
    runs: list[PlannedRun] = []
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            r = PlannedRun(row["run_id"], row["split"], repo / row["config"], row["duration"], float(row["speedup"]),
                           int(row["seed"]), float(row["initial_temperature_c"]), float(row["ambient_temperature_c"]),
                           row["description"])
            if r.split not in SPLITS:
                raise ConfigError(f"{r.run_id}: split must be one of {SPLITS}")
            p = load_simulation_params(r.config)
            got = (p.seed, p.thermal.initial_temperature_c, p.thermal.ambient_temperature_c)
            if got != (r.seed, r.initial_temperature_c, r.ambient_temperature_c):
                raise ConfigError(f"{r.run_id}: index {r.seed, r.initial_temperature_c, r.ambient_temperature_c} "
                                  f"!= config {got}")
            runs.append(r)
    if len({r.run_id for r in runs}) != len(runs):
        raise ConfigError("duplicate run_id in index")
    return runs


def is_complete(run_dir: Path) -> bool:
    try:
        meta = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False
    return bool(meta.get("completed")) and (run_dir / "export_metadata.json").exists()


def collect(run: PlannedRun, out_root: Path, host: str) -> int:
    run_dir = out_root / run.run_id
    if is_complete(run_dir):
        print(f"== {run.run_id}: already complete, skipped", flush=True)
        return 0
    print(f"== {run.run_id} ({run.split}): {run.duration} sim, speedup {run.speedup:g}", flush=True)
    before = measure(host)
    rc = subprocess.run([sys.executable, "-m", "pc.simulation.run_simulator", "--run-id", run.run_id,
                         "--config", str(run.config), "--duration", run.duration, "--speedup", f"{run.speedup:g}",
                         "--out-root", str(out_root), "--overwrite"], cwd=REPO_ROOT).returncode
    if rc != 0:
        print(f"!! {run.run_id}: simulator exit code {rc}", flush=True)
        return rc
    after = measure(host)
    (run_dir / "clock_offset.json").write_text(json.dumps({"before": before, "after": after}, indent=2) + "\n",
                                               encoding="utf-8", newline="\n")
    res = export_run(run_dir, host)
    print(f"   exported: {res['counts']} (published {res['expected_from_published']})", flush=True)
    print(f"   clock offset Pi-PC: before {before['offset_pi_minus_pc_s']:+.4f} s, "
          f"after {after['offset_pi_minus_pc_s']:+.4f} s", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--index", default=str(DEFAULT_INDEX))
    ap.add_argument("--only", nargs="*", help="run ids to collect (default: all)")
    ap.add_argument("--out-root", default=str(REPO_ROOT / "datasets" / "baseline"))
    ap.add_argument("--pi-host", default="coldpi")
    args = ap.parse_args(argv)
    runs = load_index(Path(args.index))
    if args.only:
        unknown = set(args.only) - {r.run_id for r in runs}
        if unknown:
            ap.error(f"not in index: {sorted(unknown)}")
        runs = [r for r in runs if r.run_id in args.only]
    failed = [r.run_id for r in runs if collect(r, Path(args.out_root), args.pi_host) != 0]
    print("FAILED: " + ", ".join(failed) if failed else "all runs collected", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
