"""Quick offline sanity plot of the SIMULATED refrigerator model (Task 1.1). No MQTT.

Runs the pure model for N simulated hours (default 24) and writes a PNG with four
stacked panels on one shared time axis (one y-axis per panel, no dual axes):
temperature (true vs measured, thermostat thresholds), actual compressor / defrost
state, electrical power, cumulative energy. Defrost periods are shaded in every panel.
Prints a summary table (duty cycle, cycles/h, ON/OFF durations, energy).

Usage (repo root, venv active):
    python -m pc.tools.plot_offline_run                     # 24 h, seed from simulation.yaml
    python -m pc.tools.plot_offline_run --hours 48 --seed 7
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from statistics import mean

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from pc.simulation.params import load_simulation_params  # noqa: E402
from pc.simulation.refrigerator import Refrigerator, TrueState  # noqa: E402
from shared.config_loader import REPO_ROOT  # noqa: E402

# Reference palette (dataviz skill, light mode), validated: blue/orange pass CVD checks.
BLUE, ORANGE = "#257de0", "#f47230"
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
DEFROST_SHADE = "#fde3d6"  # light tint of the orange slot, background only


def intervals(states: list[TrueState], field: str, dt: float) -> list[tuple[int, float, float]]:
    out: list[tuple[int, float, float]] = []
    for s in states:
        v = getattr(s, field)
        if out and out[-1][0] == v:
            out[-1] = (v, out[-1][1], s.sim_time_s)
        else:
            out.append((v, s.sim_time_s - dt, s.sim_time_s))
    return out


def summarize(states: list[TrueState], dt: float) -> dict[str, float]:
    hours = len(states) * dt / 3600
    comp = intervals(states, "compressor_actual", dt)
    inner = comp[1:-1] or comp
    on = [(e - s) / 60 for v, s, e in inner if v == 1]
    off = [(e - s) / 60 for v, s, e in inner if v == 0]
    defrosts = [x for x in intervals(states, "defrost_actual", dt) if x[0] == 1]
    temps = [s.true_temperature_c for s in states]
    return {
        "simulated hours": hours,
        "compressor duty cycle [%]": 100 * sum(s.compressor_actual for s in states) / len(states),
        "compressor starts per hour": sum(1 for v, _, _ in comp[1:] if v == 1) / hours,
        "ON duration mean [min]": mean(on) if on else float("nan"),
        "OFF duration mean [min]": mean(off) if off else float("nan"),
        "defrost events": len(defrosts),
        "true temperature min [C]": min(temps),
        "true temperature max [C]": max(temps),
        "energy total [Wh]": states[-1].energy_wh_cumulative,
        "energy per day [kWh/day]": states[-1].energy_wh_cumulative / hours * 24 / 1000,
    }


def style(ax: plt.Axes, ylabel: str) -> None:
    ax.set_ylabel(ylabel, color=INK2)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=INK2, labelsize=9)


def plot(states: list[TrueState], dt: float, seed: int, out: Path) -> None:
    p = load_simulation_params()
    th = p.thermostat
    h = [s.sim_time_s / 3600 for s in states]
    defrosts = [x for x in intervals(states, "defrost_actual", dt) if x[0] == 1]

    fig, axes = plt.subplots(4, 1, figsize=(12, 10), sharex=True,
                             gridspec_kw={"height_ratios": [3, 1.2, 1.6, 1.6]})
    for ax in axes:
        for _, s, e in defrosts:
            ax.axvspan(s / 3600, e / 3600, color=DEFROST_SHADE, linewidth=0, zorder=0)

    ax = axes[0]
    ax.plot(h, [s.measured_temperature_c for s in states], color=ORANGE, linewidth=0.6, alpha=0.6,
            label="measured (sensor, with noise)")
    ax.plot(h, [s.true_temperature_c for s in states], color=BLUE, linewidth=1.6, label="true (ground truth)")
    for y, txt in ((th.on_threshold_c, "ON threshold"), (th.setpoint_c, "setpoint"), (th.off_threshold_c, "OFF threshold")):
        ax.axhline(y, color=INK2, linewidth=0.8, linestyle=(0, (4, 3)) if txt != "setpoint" else "-")
        ax.text(h[-1], y, f" {txt} {y:.1f} °C", color=INK2, fontsize=8, va="center", ha="left")
    style(ax, "temperature [°C]")
    ax.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=INK)

    ax = axes[1]
    ax.fill_between(h, [s.compressor_actual for s in states], step="pre", color=BLUE, linewidth=0,
                    label="compressor ON")
    ax.fill_between(h, [s.defrost_actual for s in states], step="pre", color=ORANGE, linewidth=0,
                    label="defrost heater ON")
    ax.set_yticks([0, 1], ["OFF", "ON"])
    ax.set_ylim(0, 1.75)  # headroom so the legend never covers the bars
    style(ax, "actual state")
    ax.legend(loc="upper left", frameon=False, fontsize=9, ncol=2, labelcolor=INK)

    ax = axes[2]
    ax.step(h, [s.power_w for s in states], where="pre", color=BLUE, linewidth=1.2)
    ax.set_ylim(0, max(s.power_w for s in states) * 1.15)
    style(ax, "power [W]")

    ax = axes[3]
    ax.plot(h, [s.energy_wh_cumulative for s in states], color=BLUE, linewidth=1.6)
    ax.set_ylim(bottom=0)
    style(ax, "cumulative energy [Wh]")
    ax.set_xlabel("simulated time [h]", color=INK2)
    ax.set_xlim(0, h[-1])

    hours = h[-1]
    fig.suptitle(f"SIMULATED refrigerator – offline model run ({hours:.0f} h, seed {seed}, dt {dt:.0f} s)",
                 color=INK, fontsize=13, x=0.01, ha="left")
    fig.text(0.01, 0.955, "Simulated values, not real refrigerator measurements. "
             "Shaded bands = defrost (compressor forced OFF, heater ON).", color=INK2, fontsize=9)
    fig.tight_layout(rect=(0, 0, 0.93, 0.955))
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=120, facecolor="white")
    plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--seed", type=int, help="override the seed from simulation.yaml")
    ap.add_argument("--config", help="simulation YAML (default shared/config/simulation.yaml)")
    ap.add_argument("--out", help="PNG path (default experiments/results/offline/offline_<h>h_seed<seed>.png)")
    args = ap.parse_args(argv)

    params = load_simulation_params(args.config)
    seed = params.seed if args.seed is None else args.seed
    fridge = Refrigerator(params, seed=seed)
    states = fridge.run_for(args.hours * 3600)
    out = Path(args.out) if args.out else (
        REPO_ROOT / "experiments" / "results" / "offline" / f"offline_{args.hours:g}h_seed{seed}.png")
    plot(states, params.dt_s, seed, out)

    print(f"SIMULATED offline run: {args.hours:g} h, seed {seed}, dt {params.dt_s:g} s, {len(states)} steps")
    for k, v in summarize(states, params.dt_s).items():
        print(f"  {k:<30} {v:10.2f}" if isinstance(v, float) else f"  {k:<30} {v:10d}")
    print(f"plot: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
