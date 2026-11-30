"""Verify a controller-manipulation experiment (Task 2.4): actual vs reported controller/energy, and plot it.

Runs the generic checks of pc.attacks.verify_attack (Pi DB contents == sent_messages.jsonl, true temperature
over the window) and adds:

* ground truth really modified: the forced defrost (heater ON, compressor OFF) in exactly the attacked
  steps, true temperature at window start / peak / minutes above 8 °C;
* actual vs reported per field (compressor, defrost, power, energy): mismatching steps inside the window,
  and NONE outside it;
* primary temperature honest: reported == measured for every step;
* energy: hidden energy at the end of the window (actual - reported cumulative), and the jump of the
  reported counter on the first step after the window;
* Pi DB: the controller rows the Pi stored for the window carry the manipulated values;
* the plot <run_dir>/plots/actual_vs_reported.png.

    python -m pc.attacks.verify_controller datasets/attacks/ctrl-cool-energy-honest
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

from pc.analysis.plot_attack import plot
from pc.attacks.verify_attack import COLD_CHAIN_LIMIT_C, load_labels, verify

FIELDS = {"compressor": ("compressor_actual", "reported_compressor"),
          "defrost": ("defrost_actual", "reported_defrost"),
          "power_w": ("power_w", "reported_power_w"),
          "energy_wh_cumulative": ("energy_wh_cumulative", "reported_energy_wh_cumulative")}


def offline_analysis(run_dir: Path) -> dict[str, Any]:
    g = pd.read_csv(run_dir / "ground_truth.csv").set_index("step")
    labels = load_labels(run_dir)
    att = next(r for r in labels if r["label"] == "attack")
    ovr = next((r for r in labels if r["label"] == "ground_truth_override"), None)
    first, last = int(att["first_attacked_step"]), int(att["last_attacked_step"])
    inside = g.loc[first:last]
    outside = g.drop(index=inside.index)
    dt = float(g["sim_time_s"].diff().median())

    mism: dict[str, Any] = {}
    for name, (a, r) in FIELDS.items():
        diff_in = (inside[a].round(4) != inside[r].round(4))
        diff_out = (outside[a].round(4) != outside[r].round(4))
        mism[name] = {"steps_in_window_mismatched": int(diff_in.sum()), "steps_in_window": int(len(inside)),
                      "steps_outside_window_mismatched": int(diff_out.sum()),
                      "actual_values_in_window": sorted(float(x) for x in inside[a].unique())[:6],
                      "reported_values_in_window": sorted(float(x) for x in inside[r].unique())[:6]}
    forced = g["defrost_source"].fillna("").astype(str).str.contains("forced")
    t_in = inside["true_temperature_c"]
    hot = g["true_temperature_c"] > COLD_CHAIN_LIMIT_C
    after = last + 1 if last + 1 in g.index else None
    return {
        "window_steps": [first, last],
        "ground_truth_override": {
            "label": ovr, "forced_steps": int(forced.sum()),
            "forced_steps_equal_attacked_steps": bool(forced.loc[first:last].all() and not forced.drop(
                index=inside.index).any()),
            "true_temperature_at_window_start_c": float(t_in.iloc[0]),
            "true_temperature_peak_c": float(g["true_temperature_c"].max()),
            "peak_sim_h": float(g["sim_time_s"].loc[g["true_temperature_c"].idxmax()] / 3600),
            "minutes_true_above_limit": float(hot.sum() * dt / 60),
            "minutes_true_above_limit_in_window": float(hot.loc[first:last].sum() * dt / 60),
        },
        "actual_vs_reported": mism,
        "primary_reported_equals_measured": bool(
            (g["reported_temperature_c"].round(3) == g["measured_temperature_c"].round(3)).all()),
        "energy": {
            "hidden_wh_at_window_end": float(inside["energy_wh_cumulative"].iloc[-1]
                                             - inside["reported_energy_wh_cumulative"].iloc[-1]),
            "reported_jump_after_window_wh": (float(g.at[after, "reported_energy_wh_cumulative"]
                                                    - inside["reported_energy_wh_cumulative"].iloc[-1])
                                              if after else None),
            "actual_increase_same_step_wh": (float(g.at[after, "energy_wh_cumulative"]
                                                   - inside["energy_wh_cumulative"].iloc[-1]) if after else None),
        },
    }


def pi_controller_rows(run_dir: Path, first: int, last: int) -> dict[str, Any]:
    """What the Pi stored on the controller topic for the attacked steps (matched by sim_time_s)."""
    g = pd.read_csv(run_dir / "ground_truth.csv").set_index("step")
    times = set(g.loc[first:last, "sim_time_s"].round(3))
    p = run_dir / "received" / "received_controller_telemetry.csv"
    with p.open(encoding="utf-8", newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if round(float(r["sim_time_s"]), 3) in times]
    return {"controller_rows_in_window": len(rows),
            "stored_states": dict(Counter(f"compressor={r['compressor_reported']},defrost={r['defrost_reported']}"
                                          for r in rows))}


def controller_extra(run_dir: Path, pi: dict[str, Any] | None, host: str) -> dict[str, Any]:
    a = offline_analysis(run_dir)
    out: dict[str, Any] = {"offline": a, "plot": str(plot(run_dir).relative_to(run_dir).as_posix())}
    o, m, en = a["ground_truth_override"], a["actual_vs_reported"], a["energy"]
    s = (f"ground truth modified: forced defrost in {o['forced_steps']} steps "
         f"(= attacked steps: {o['forced_steps_equal_attacked_steps']}), true {o['true_temperature_at_window_start_c']:.2f}"
         f" -> {o['true_temperature_peak_c']:.2f} C, {o['minutes_true_above_limit']:.0f} min > {COLD_CHAIN_LIMIT_C:g} C; "
         f"mismatch in window: compressor {m['compressor']['steps_in_window_mismatched']}, defrost "
         f"{m['defrost']['steps_in_window_mismatched']}, power {m['power_w']['steps_in_window_mismatched']} of "
         f"{m['compressor']['steps_in_window']} steps (outside: "
         f"{sum(v['steps_outside_window_mismatched'] for v in m.values())}); primary honest "
         f"{a['primary_reported_equals_measured']}; hidden energy {en['hidden_wh_at_window_end']:.1f} Wh")
    if pi is not None:
        p = pi_controller_rows(run_dir, *a["window_steps"])
        out["pi_db"] = p
        s += f"; Pi stored for the window: {p['stored_states']}"
    out["summary"] = s
    return out


def verify_controller(run_dir: Path, host: str = "coldpi", with_pi: bool = True) -> dict[str, Any]:
    return verify(run_dir, host, with_pi, extra=controller_extra)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir")
    ap.add_argument("--pi-host", default="coldpi")
    ap.add_argument("--no-pi", action="store_true")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    out = verify_controller(Path(args.run_dir), args.pi_host, not args.no_pi)
    print(out["summary"])
    return 0 if out["pi_db"] is None or out["pi_db"]["match"] else 1


if __name__ == "__main__":
    sys.exit(main())
