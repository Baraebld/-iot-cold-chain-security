"""Plot ACTUAL vs REPORTED for an attack run (Task 2.4): true temperature, controller states, power, energy.

Reads <run_dir>/ground_truth.csv (actual model columns + reported_* columns written by the attack runner)
and labels.csv. Blue = actual (ground truth), orange = reported (what the device path published). The attack
window is shaded. All data SIMULATED.

    python -m pc.analysis.plot_attack datasets/attacks/ctrl-cool-energy-honest
    python -m pc.analysis.plot_attack datasets/attacks/ctrl-cool-energy-honest --out experiments/results/attacks/controller/x.png
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from pc.analysis.plot_run import AXIS, BLUE, GRID, INK, INK2, ORANGE  # noqa: E402

WINDOW_SHADE = "#ececec"
COLD_CHAIN_LIMIT_C = 8.0


def _style(ax: plt.Axes, ylabel: str) -> None:
    ax.set_ylabel(ylabel, color=INK2, fontsize=9)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(AXIS)
    ax.tick_params(colors=INK2, labelsize=8.5)


def _spans(t_h: np.ndarray, on: np.ndarray, dt_h: float) -> list[tuple[float, float]]:
    """(start, width) of runs where on == 1; a row at time t covers (t - dt, t]."""
    out, start = [], None
    for t, v in zip(t_h, on):
        if v and start is None:
            start = t - dt_h
        elif not v and start is not None:
            out.append((start, t - dt_h - start))
            start = None
    if start is not None:
        out.append((start, t_h[-1] - start))
    return out


def plot(run_dir: Path, out: Path | None = None) -> Path:
    g = pd.read_csv(run_dir / "ground_truth.csv")
    if "reported_compressor" not in g.columns:
        raise ValueError(f"{run_dir} has no reported_* columns (runs from Task 2.4 on have them)")
    with (run_dir / "labels.csv").open(encoding="utf-8", newline="") as fh:
        labels = list(csv.DictReader(fh))
    att = next(r for r in labels if r["label"] == "attack")
    t = g["sim_time_s"].to_numpy() / 3600
    dt_h = float(np.median(np.diff(t)))
    w0, w1 = float(att["start_sim_s"]) / 3600, float(att["end_sim_s"]) / 3600

    fig, axes = plt.subplots(4, 1, figsize=(11, 9.2), sharex=True,
                             gridspec_kw={"height_ratios": [2.4, 1.3, 1.3, 1.3], "hspace": 0.18})
    for ax in axes:
        ax.axvspan(w0, w1, color=WINDOW_SHADE, linewidth=0, zorder=0)

    ax = axes[0]
    ax.plot(t, g["true_temperature_c"], color=BLUE, linewidth=1.4, label="true temperature (actual, ground truth)")
    ax.plot(t, g["reported_temperature_c"], color=ORANGE, linewidth=0.6, alpha=0.85,
            label="primary temperature reported (honest in this attack)")
    ax.axhline(COLD_CHAIN_LIMIT_C, color=INK2, linewidth=0.7, linestyle=(0, (4, 3)), zorder=1)
    ax.text(1.005, COLD_CHAIN_LIMIT_C, f"{COLD_CHAIN_LIMIT_C:g} °C limit", transform=ax.get_yaxis_transform(),
            color=INK2, fontsize=8, va="center")
    _style(ax, "temperature [°C]")
    ax.legend(loc="upper right", frameon=False, fontsize=8.5, labelcolor=INK)
    ax.set_title(f"{run_dir.name}: actual vs reported (SIMULATED). Shaded: attack window "
                 f"{w0:.2f}-{w1:.2f} h (forced defrost + manipulated reports)", loc="left", fontsize=10, color=INK)

    ax = axes[1]
    lanes = [("compressor actual", g["compressor_actual"], BLUE), ("compressor reported", g["reported_compressor"], ORANGE),
             ("defrost actual", g["defrost_actual"], BLUE), ("defrost reported", g["reported_defrost"], ORANGE)]
    for i, (name, s, c) in enumerate(lanes):
        y = len(lanes) - 1 - i
        ax.broken_barh(_spans(t, s.fillna(0).to_numpy().astype(int), dt_h), (y - 0.35, 0.7), facecolors=c,
                       linewidth=0)
    ax.set_yticks(range(len(lanes)))
    ax.set_yticklabels([n for n, _, _ in reversed(lanes)], fontsize=8.5)
    ax.set_ylim(-0.6, len(lanes) - 0.4)
    _style(ax, "ON (bar)")
    ax.grid(False)

    ax = axes[2]
    ax.step(t, g["power_w"], where="pre", color=BLUE, linewidth=1.2, label="power actual")
    ax.step(t, g["reported_power_w"], where="pre", color=ORANGE, linewidth=1.0, linestyle=(0, (4, 2)),
            label="power reported")
    _style(ax, "power [W]")
    ax.legend(loc="upper right", frameon=False, fontsize=8.5, labelcolor=INK)

    ax = axes[3]
    ax.plot(t, g["energy_wh_cumulative"], color=BLUE, linewidth=1.2, label="cumulative energy actual")
    ax.plot(t, g["reported_energy_wh_cumulative"], color=ORANGE, linewidth=1.0, linestyle=(0, (4, 2)),
            label="cumulative energy reported")
    _style(ax, "energy [Wh]")
    ax.legend(loc="upper left", frameon=False, fontsize=8.5, labelcolor=INK)
    ax.set_xlabel("simulated time [h]", color=INK2, fontsize=9)
    ax.set_xlim(t[0] - dt_h, t[-1])

    out = out or run_dir / "plots" / "actual_vs_reported.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=130, bbox_inches="tight")
    plt.close(fig)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    print(plot(Path(args.run_dir), Path(args.out) if args.out else None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
