"""Normal ENERGY behaviour of the SIMULATED refrigerator from the DEVELOPMENT baselines (Task 3.5, Defense 3).

Input: the Pi-received energy telemetry of the development baseline runs (datasets/baseline/index.csv, split
development; evaluation runs are never read). Output: datasets/processed/energy_baseline.json with
  * rolling-window energy [Wh] over 1 h, 6 h and 24 h of sim time (sliding by one step, complete windows only),
    whole run and steady state (after the first compressor transition),
  * the longest continuous stretch of above-standby power (compressor or heater running),
  * the energy-integration residual  dE - P * dt / 3600  between consecutive messages (validation of the
    telemetry itself: rounding only),
  * per-step power levels.
These numbers are the reference for raspberry_pi/config/detection.yaml (energy_monitor); pytest checks the link.

    python -m pc.analysis.energy_baseline
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from shared.config_loader import REPO_ROOT
from shared.timeutil import utc_now_iso

BASELINE_DIR = REPO_ROOT / "datasets" / "baseline"
OUT = REPO_ROOT / "datasets" / "processed" / "energy_baseline.json"
WINDOWS_H = (1, 6, 24)
ACTIVE_POWER_W = 30.0   # above standby (5 W) + tolerance: compressor (105 W) or heater (305 W) running


def q(x: pd.Series | np.ndarray) -> dict[str, float]:
    s = pd.Series(x).dropna()
    if s.empty:
        return {"n": 0}
    out = {"n": int(len(s)), "mean": float(s.mean()), "std": float(s.std()), "min": float(s.min()),
           "max": float(s.max())}
    for p in (1, 5, 50, 95, 99, 99.9):
        out[f"p{p:g}"] = float(np.percentile(s, p))
    return {k: round(v, 4) if isinstance(v, float) else v for k, v in out.items()}


def load(run: str) -> pd.DataFrame:
    e = pd.read_csv(BASELINE_DIR / run / "received_energy.csv")
    e = e.drop_duplicates("sim_time_s").sort_values("sim_time_s").reset_index(drop=True)
    return e


def rolling_energy(e: pd.DataFrame, hours: float) -> pd.Series:
    """E(t) - E(t - W) for every t with a sample exactly W earlier (complete windows)."""
    s = e.set_index("sim_time_s")["energy_wh_cumulative"]
    w = hours * 3600.0
    prev = s.reindex(s.index - w).to_numpy()
    return pd.Series(s.to_numpy() - prev, index=s.index).dropna()


def active_runs_s(e: pd.DataFrame, dt: float) -> list[float]:
    on = (e["power_w"] > ACTIVE_POWER_W).to_numpy()
    runs, n = [], 0
    for v in on:
        if v:
            n += 1
        elif n:
            runs.append(n * dt)
            n = 0
    if n:
        runs.append(n * dt)
    return runs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    idx = [r for r in csv.DictReader((BASELINE_DIR / "index.csv").open(encoding="utf-8")) if r["split"] == "development"]
    stats = json.loads((REPO_ROOT / "datasets" / "processed" / "baseline_stats.json").read_text(encoding="utf-8"))
    steady_from = {r["run_id"]: r["steady_state_from_s"] for r in stats["source_runs"]}
    roll: dict[str, list[pd.Series]] = {f"{h}h": [] for h in WINDOWS_H}
    roll_steady: dict[str, list[pd.Series]] = {f"{h}h": [] for h in WINDOWS_H}
    active, resid, power, runs = [], [], [], []
    per_run: dict[str, Any] = {}
    for r in idx:
        rid = r["run_id"]
        e = load(rid)
        dt = float(e["sim_time_s"].diff().median())
        d_t = e["sim_time_s"].diff()
        d_e = e["energy_wh_cumulative"].diff()
        ok = d_t.round(6) == dt
        resid.append((d_e - e["power_w"] * d_t / 3600.0)[ok])
        power.append(e["power_w"])
        a = active_runs_s(e, dt)
        active += a
        for h in WINDOWS_H:
            s = rolling_energy(e, h)
            roll[f"{h}h"].append(s)
            roll_steady[f"{h}h"].append(s[s.index - h * 3600.0 >= steady_from[rid]])
        per_run[rid] = {"ambient_temperature_c": float(r["ambient_temperature_c"]),
                        "sim_hours": float(e["sim_time_s"].iloc[-1]) / 3600,
                        "messages": int(len(e)), "gaps": int((~ok).sum() - 1),
                        "max_1h_wh": round(float(roll["1h"][-1].max()), 4),
                        "max_6h_wh": round(float(roll["6h"][-1].max()), 4) if len(roll["6h"][-1]) else None,
                        "max_24h_wh": round(float(roll["24h"][-1].max()), 4) if len(roll["24h"][-1]) else None,
                        "longest_active_s": max(a) if a else 0.0,
                        "cumulative_decreases": int((d_e < 0).sum())}
        runs.append(rid)
    pw = pd.concat(power)
    levels = pw.round(3).value_counts().sort_index()
    out = {
        "description": "Normal ENERGY behaviour of the SIMULATED refrigerator, DEVELOPMENT baselines only "
                       "(evaluation runs held out). Pi-received energy telemetry.",
        "data_origin": "simulated", "generated_utc": utc_now_iso(), "generator": "pc/analysis/energy_baseline.py",
        "source_runs": runs, "per_run": per_run,
        "units": {"energy": "Wh", "power": "W", "time": "s (sim)"},
        "rolling_energy_wh": {k: q(pd.concat(v)) for k, v in roll.items()},
        "rolling_energy_wh_steady_state": {k: q(pd.concat(v)) for k, v in roll_steady.items()},
        "rolling_note": "E(t) - E(t - W), sliding by one step, complete windows only. 'steady_state' windows start "
                        "after the first compressor transition (no start-up pull-down).",
        "active_power_threshold_w": ACTIVE_POWER_W,
        "longest_active_s": q(pd.Series(active)),
        "active_note": "lengths of continuous stretches with power_w > 30 W (compressor and/or heater running); a "
                       "defrost followed directly by the recovery ON segment is one stretch",
        "integration_residual_wh": q(pd.concat(resid)),
        "integration_note": "dE - power_w * dt / 3600 between consecutive messages (dt = 10 s); non-zero only by the "
                            "4-decimal rounding of energy_wh_cumulative",
        "power_levels_w": {f"{k:g}": int(v) for k, v in levels.items()},
    }
    args.out.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: out[k] for k in ("per_run", "rolling_energy_wh", "rolling_energy_wh_steady_state",
                                          "longest_active_s", "integration_residual_wh", "power_levels_w")},
                     indent=1))
    print(f"-> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
