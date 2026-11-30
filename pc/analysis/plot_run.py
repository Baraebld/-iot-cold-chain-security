"""Plot one baseline run (Task 1.3): ground truth vs measured vs received at the Pi.

Layout, 4 rows x 2 columns, one y-axis per panel (no dual axes):
  left  = whole run   | right = zoom window (default 4-10 sim-h, contains the first defrost)
  row 1 temperature:  true (ground truth) and received | true, measured (sensor) and received (dots)
  row 2 compressor:   duty cycle per sim-hour [%]      | compressor / defrost states (received)
  row 3 power:        mean per sim-hour [W]            | received power [W]
  row 4 energy:       received cumulative energy [kWh] (both columns)
Defrost periods are shaded in every panel. The zoom window is outlined in the left column.

    python -m pc.analysis.plot_run                               # every run in the index
    python -m pc.analysis.plot_run datasets/baseline/baseline-003 --zoom-start-h 30
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from pc.analysis.run_data import DEFAULT_INDEX, RunData, load_indexed_runs, load_run  # noqa: E402
from shared.config_loader import REPO_ROOT  # noqa: E402

DEFAULT_OUT = REPO_ROOT / "experiments" / "results" / "baseline"
# Reference palette (dataviz skill, light mode): blue / orange categorical slots + neutral gray
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#8c8c8c"
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
DEFROST_SHADE = "#fde3d6"
ZOOM_EDGE = "#9a9a9a"


def spans(t_h: np.ndarray, flag: np.ndarray, dt_h: float) -> list[tuple[float, float]]:
    """[start, end) hours of consecutive flag==1 samples. A sample at t covers (t - dt, t]."""
    out: list[tuple[float, float]] = []
    on = np.flatnonzero(np.diff(np.concatenate([[0], flag.astype(int), [0]])))
    for a, b in zip(on[::2], on[1::2]):
        out.append((t_h[a] - dt_h, t_h[b - 1]))
    return out


def style(ax: plt.Axes, ylabel: str | None = None) -> None:
    if ylabel:
        ax.set_ylabel(ylabel, color=INK2, fontsize=9)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=INK2, labelsize=8)


def hourly(t_h: np.ndarray, values: np.ndarray, dt_h: float) -> tuple[np.ndarray, np.ndarray]:
    hour = np.floor((t_h - dt_h) + 1e-9).astype(int)  # sample (t-dt, t] belongs to hour floor(t-dt)
    s = pd.Series(values).groupby(hour).mean()
    return s.index.to_numpy(dtype=float), s.to_numpy()


def plot_run(rd: RunData, out_dir: Path, zoom_start_h: float = 4.0, zoom_hours: float = 6.0) -> Path:
    dt_h = rd.dt_s / 3600
    th = rd.params["thermostat"]
    gt = rd.ground_truth
    prim = rd.received["primary"].sort_values("sequence")
    ctrl = rd.received["controller"].sort_values("sequence")
    enr = rd.received["energy"].sort_values("sequence")
    tg, tp, tc, te = (gt["sim_time_s"].to_numpy() / 3600, prim["sim_time_s"].to_numpy() / 3600,
                      ctrl["sim_time_s"].to_numpy() / 3600, enr["sim_time_s"].to_numpy() / 3600)
    end_h = float(tg[-1])
    z0, z1 = zoom_start_h, min(zoom_start_h + zoom_hours, end_h)
    defrost = spans(tc, ctrl["defrost_reported"].to_numpy(), dt_h)

    fig, axes = plt.subplots(4, 2, figsize=(15, 10.5), sharex="col",
                             gridspec_kw={"height_ratios": [3, 1.4, 1.4, 1.4], "width_ratios": [1.6, 1]})
    for ax in axes.ravel():
        for a, b in defrost:
            ax.axvspan(a, b, color=DEFROST_SHADE, linewidth=0, zorder=0)
    for ax in axes[:, 0]:
        ax.axvspan(z0, z1, facecolor="none", edgecolor=ZOOM_EDGE, linewidth=0.9, linestyle=(0, (3, 2)), zorder=1)
    for ax in axes[:, 1]:
        ax.set_xlim(z0, z1)

    def thresholds(ax: plt.Axes, label: bool) -> None:
        for y, txt in ((th["setpoint_c"] + th["hysteresis_band_c"], "ON"), (th["setpoint_c"], "setpoint"),
                       (th["setpoint_c"] - th["hysteresis_band_c"], "OFF")):
            ax.axhline(y, color=INK2, linewidth=0.7, linestyle="-" if txt == "setpoint" else (0, (4, 3)), zorder=1)
            if label:
                ax.text(1.005, y, f"{txt} {y:.0f} °C", transform=ax.get_yaxis_transform(), color=INK2,
                        fontsize=7.5, va="center")

    # row 1: temperature
    ax = axes[0, 0]
    ax.plot(tp, prim["temperature_c"], color=ORANGE, linewidth=0.35, alpha=0.7, label="received at Pi (reported)")
    ax.plot(tg, gt["true_temperature_c"], color=BLUE, linewidth=1.0, label="true (ground truth)")
    thresholds(ax, label=False)
    style(ax, "temperature [°C]")
    ax.legend(loc="upper right", frameon=False, fontsize=8.5, labelcolor=INK)
    ax.set_title("whole run", loc="left", fontsize=10, color=INK)

    ax = axes[0, 1]
    zg = (tg >= z0 - dt_h) & (tg <= z1)
    zp = (tp >= z0 - dt_h) & (tp <= z1)
    ax.plot(tg[zg], gt["measured_temperature_c"][zg], color=GRAY, linewidth=0.8, label="measured (sensor, noisy)")
    ax.plot(tp[zp], prim["temperature_c"][zp], linestyle="none", marker="o", markersize=2.2, color=ORANGE,
            label="received at Pi")
    ax.plot(tg[zg], gt["true_temperature_c"][zg], color=BLUE, linewidth=1.6, label="true (ground truth)")
    thresholds(ax, label=True)
    style(ax)
    ax.legend(loc="upper left", frameon=False, fontsize=8, labelcolor=INK)
    ax.set_title(f"zoom {z0:g}–{z1:g} sim-h", loc="left", fontsize=10, color=INK)

    # row 2: compressor
    ax = axes[1, 0]
    hx, duty = hourly(tc, ctrl["compressor_reported"].to_numpy(), dt_h)
    ax.bar(hx + 0.5, duty * 100, width=0.8, color=BLUE, linewidth=0)
    ax.set_ylim(0, 105)
    style(ax, "compressor duty\nper sim-hour [%]")

    ax = axes[1, 1]
    zc = (tc >= z0 - dt_h) & (tc <= z1)
    ax.fill_between(tc[zc], ctrl["compressor_reported"][zc], step="pre", color=BLUE, linewidth=0, label="compressor ON")
    ax.fill_between(tc[zc], ctrl["defrost_reported"][zc], step="pre", color=ORANGE, linewidth=0, label="defrost ON")
    ax.set_yticks([0, 1], ["OFF", "ON"])
    ax.set_ylim(0, 1.8)
    style(ax, "reported state")
    ax.legend(loc="upper left", frameon=False, fontsize=8, ncol=2, labelcolor=INK)

    # row 3: power
    ax = axes[2, 0]
    hx, pw = hourly(te, enr["power_w"].to_numpy(), dt_h)
    ax.step(np.append(hx, hx[-1] + 1), np.append(pw, pw[-1]), where="post", color=BLUE, linewidth=1.1)
    ax.set_ylim(0, max(pw.max() * 1.15, 1))
    style(ax, "mean power\nper sim-hour [W]")

    ax = axes[2, 1]
    ze = (te >= z0 - dt_h) & (te <= z1)
    ax.step(te[ze], enr["power_w"][ze], where="pre", color=BLUE, linewidth=1.1)
    ax.set_ylim(0, enr["power_w"].max() * 1.15)
    style(ax, "power [W]")

    # row 4: cumulative energy
    for col, mask in ((0, slice(None)), (1, ze)):
        ax = axes[3, col]
        ax.plot(te[mask], enr["energy_wh_cumulative"].to_numpy()[mask] / 1000, color=BLUE, linewidth=1.4)
        style(ax, "cumulative energy [kWh]" if col == 0 else None)
        ax.set_xlabel("simulated time [h]", color=INK2, fontsize=9)
    axes[3, 0].set_ylim(bottom=0)
    if end_h >= 12:
        axes[3, 0].set_xticks(np.arange(0, end_h + 0.01, 24 if end_h > 72 else 6))
    axes[3, 0].set_xlim(0, end_h)

    m = rd.meta
    p = rd.params["thermal"]
    fig.suptitle(f"{rd.run_id} ({rd.split or 'no split'}): SIMULATED refrigerator, normal operation, no attacks.  "
                 f"seed {m['seed']} · {end_h:.0f} sim-h · T0 {p['initial_temperature_c']:g} °C · ambient "
                 f"{p['ambient_temperature_c']:g} °C · speedup {m['speedup']:g}",
                 x=0.01, ha="left", fontsize=11.5, color=INK)
    fig.text(0.01, 0.005, "Shaded: defrost (from received defrost state). Dashed box: zoom window. "
             "Received values are what the Pi ingestion stored. They equal the measured values (rounded), see quality report.",
             fontsize=8, color=INK2)
    fig.tight_layout(rect=(0, 0.015, 0.985, 0.97))
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{rd.run_id}.png"
    fig.savefig(out, dpi=130)
    plt.close(fig)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dirs", nargs="*", help="run folders (default: every run in the index)")
    ap.add_argument("--index", default=str(DEFAULT_INDEX))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    ap.add_argument("--zoom-start-h", type=float, default=4.0)
    ap.add_argument("--zoom-hours", type=float, default=6.0)
    args = ap.parse_args(argv)
    runs = [load_run(p) for p in args.run_dirs] if args.run_dirs else load_indexed_runs(Path(args.index))
    for rd in runs:
        print(plot_run(rd, Path(args.out_dir), args.zoom_start_h, args.zoom_hours))
    return 0


if __name__ == "__main__":
    sys.exit(main())
