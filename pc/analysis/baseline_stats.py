"""Baseline statistics for Part 3 (Task 1.3) -> datasets/processed/baseline_stats.json.

Only DEVELOPMENT runs (datasets/baseline/index.csv) are used. Evaluation runs are held out so that
Part 3 thresholds are never tuned on them. Statistics come from the RECEIVED data (what the Pi
detectors will see). The one exception is the sensor-noise estimate, which needs the ground truth
and is labelled as such.

Segment conventions: a sample at sim_time t describes the step (t - dt, t]. A run of equal compressor
states is a segment of n samples = n * dt seconds. The first and last segment of every run are
censored (cut by the run start/end) and excluded. OFF segments that contain a defrost, the ON
segment right after them (recovery) and ON segments ended by a defrost start (cut at min_on_s) are
reported separately from normal thermostat cycles.
"Steady state" starts at the first compressor transition of a run (after the start-up pull-down).

    python -m pc.analysis.baseline_stats
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from pc.analysis.plot_run import BLUE, INK, INK2, style  # noqa: E402
from pc.analysis.run_data import DEFAULT_INDEX, RunData, load_indexed_runs  # noqa: E402
from shared.config_loader import REPO_ROOT  # noqa: E402
from shared.timeutil import utc_now_iso  # noqa: E402

DEFAULT_JSON = REPO_ROOT / "datasets" / "processed" / "baseline_stats.json"
DEFAULT_FIG_DIR = REPO_ROOT / "experiments" / "results" / "baseline"
PCTS = (1, 5, 25, 50, 75, 95, 99)
RATE_WINDOW_S = 600.0


def dist(values: Iterable[float]) -> dict[str, Any]:
    v = np.asarray(list(values), dtype=float)
    if v.size == 0:
        return {"n": 0}
    q = np.percentile(v, PCTS)
    out: dict[str, Any] = {"n": int(v.size), "mean": float(v.mean()), "std": float(v.std(ddof=1)) if v.size > 1 else 0.0,
                           "min": float(v.min()), "max": float(v.max())}
    out.update({f"p{p}": float(x) for p, x in zip(PCTS, q)})
    return out


def segments(x: np.ndarray) -> list[tuple[int, int, int]]:
    """(value, start index, end index exclusive) of runs of equal values."""
    if len(x) == 0:
        return []
    edges = np.flatnonzero(np.diff(x)) + 1
    starts = np.concatenate([[0], edges])
    ends = np.concatenate([edges, [len(x)]])
    return [(int(x[s]), int(s), int(e)) for s, e in zip(starts, ends)]


def run_stats(rd: RunData) -> dict[str, Any]:
    dt = rd.dt_s
    ctrl = rd.received["controller"].sort_values("sequence")
    prim = rd.received["primary"].sort_values("sequence").set_index("sequence")
    enr = rd.received["energy"].sort_values("sequence").set_index("sequence")
    seq = ctrl["sequence"].to_numpy()
    comp = ctrl["compressor_reported"].to_numpy()
    dfr = ctrl["defrost_reported"].to_numpy()
    t = ctrl["sim_time_s"].to_numpy()
    temp = prim["temperature_c"].reindex(seq).to_numpy()
    power = enr["power_w"].reindex(seq).to_numpy()
    energy = enr["energy_wh_cumulative"].reindex(seq).to_numpy()

    segs = segments(comp)
    steady_i = segs[0][2] if len(segs) > 1 else 0
    on_normal, on_post_defrost, on_interrupted, off_normal, off_with_defrost = [], [], [], [], []
    prev_had_defrost = False
    for k, (v, s, e) in enumerate(segs):
        has_defrost = bool(dfr[s:e].any())
        censored = k == 0 or k == len(segs) - 1
        if not censored:
            dur = (e - s) * dt
            if v == 1:
                interrupted = dfr[e] == 1  # the next OFF segment starts with a defrost
                if prev_had_defrost:
                    on_post_defrost.append(dur)
                elif interrupted:
                    on_interrupted.append(dur)
                else:
                    on_normal.append(dur)
            else:
                (off_with_defrost if has_defrost else off_normal).append(dur)
        prev_had_defrost = v == 0 and has_defrost

    # defrost events (excluding one cut by the run end)
    dsegs = [(s, e) for v, s, e in segments(dfr) if v == 1 and e < len(dfr)]
    defrost_dur = [(e - s) * dt for s, e in dsegs]
    defrost_start_s = [float(t[s] - dt) for s, _ in dsegs]
    defrost_rise = [float(temp[e - 1] - temp[s - 1]) for s, e in dsegs if s > 0]

    # per complete sim-hour: switches and duty, steady state only
    hour = ((t - dt) // 3600).astype(int)
    switch = np.concatenate([[0], (np.diff(comp) != 0).astype(int)])
    n_per_hour = int(round(3600 / dt))
    hours_sw, hours_duty = [], []
    for h in np.unique(hour):
        m = hour == h
        if m.sum() == n_per_hour and np.flatnonzero(m)[0] >= steady_i:
            hours_sw.append(int(switch[m].sum()))
            hours_duty.append(float(comp[m].mean()))

    # daily energy for every complete sim-day
    n_per_day = int(round(86400 / dt))
    days = []
    for d in range(len(energy) // n_per_day):
        e0 = 0.0 if d == 0 else energy[d * n_per_day - 1]
        days.append({"day": d + 1, "energy_wh": round(float(energy[(d + 1) * n_per_day - 1] - e0), 4),
                     "includes_startup": d == 0})

    st = slice(steady_i, None)
    # temperature rate over RATE_WINDOW_S windows lying entirely inside one state (one segment)
    w = int(round(RATE_WINDOW_S / dt))
    state = np.where(dfr == 1, 2, comp)  # 0 off, 1 compressor on, 2 defrost
    seg_id = np.concatenate([[0], np.cumsum(np.diff(state) != 0)])
    i0 = np.arange(steady_i, len(temp) - w)
    i0 = i0[seg_id[i0] == seg_id[i0 + w]]
    rate = (temp[i0 + w] - temp[i0]) / (w * dt) * 3600
    names = {0: "compressor_off", 1: "compressor_on", 2: "defrost"}
    gt = rd.ground_truth
    return {
        "run_id": rd.run_id, "sim_hours": len(seq) * dt / 3600, "steady_state_from_s": float(t[steady_i] - dt),
        "on_normal": on_normal, "on_post_defrost": on_post_defrost, "on_interrupted": on_interrupted, "off_normal": off_normal,
        "off_with_defrost": off_with_defrost, "defrost_duration": defrost_dur, "defrost_start": defrost_start_s,
        "defrost_rise": defrost_rise, "hours_switches": hours_sw, "hours_duty": hours_duty, "days": days,
        "temp_steady": temp[st], "temp_steady_no_defrost": temp[st][dfr[st] == 0],
        "rate": {names[k]: rate[state[i0] == k] for k in names},
        "power": power, "comp": comp, "dfr": dfr,
        "duty_steady": float(comp[st].mean()),
        "transitions_per_hour_steady": float(switch[st].sum() / (len(comp[st]) * dt / 3600)),
        "noise_gt": (gt["measured_temperature_c"] - gt["true_temperature_c"]).to_numpy(),
    }


def compute(runs: list[RunData]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not runs:
        raise ValueError("no development runs found")
    per = [run_stats(r) for r in runs]
    cat = lambda key: np.concatenate([np.asarray(p[key], dtype=float) for p in per])  # noqa: E731
    p0 = runs[0].params
    for r in runs[1:]:
        for sec in ("thermostat", "defrost", "energy"):
            if r.params[sec] != p0[sec]:
                raise ValueError(f"{r.run_id}: {sec} parameters differ from {runs[0].run_id}; stats would be mixed")
    power = cat("power")
    comp, dfr = cat("comp"), cat("dfr")
    levels = []
    for lvl in np.unique(np.round(power, 2)):
        m = np.round(power, 2) == lvl
        states = sorted({(int(c), int(d)) for c, d in zip(comp[m], dfr[m])})
        levels.append({"power_w": float(lvl), "fraction_of_time": float(m.mean()), "samples": int(m.sum()),
                       "states": [{"compressor": c, "defrost": d} for c, d in states]})
    days = [dict(d, run_id=p["run_id"]) for p in per for d in p["days"]]
    full_days = [d["energy_wh"] for d in days if not d["includes_startup"]]
    defrost_starts = [s for p in per for s in p["defrost_start"]]
    intervals = [b - a for p in per for a, b in zip(p["defrost_start"], p["defrost_start"][1:])]
    stats: dict[str, Any] = {
        "description": "Normal-operation statistics of the SIMULATED refrigerator, computed from the DEVELOPMENT "
                       "baseline runs only (evaluation runs held out). Values are from data received at the Pi "
                       "unless marked ground_truth.",
        "data_origin": "simulated",
        "generated_utc": utc_now_iso(),
        "generator": "pc/analysis/baseline_stats.py",
        "source_runs": [{"run_id": r.run_id, "split": r.split, "seed": r.meta["seed"],
                         "sim_hours": per[i]["sim_hours"],
                         "initial_temperature_c": r.params["thermal"]["initial_temperature_c"],
                         "ambient_temperature_c": r.params["thermal"]["ambient_temperature_c"],
                         "steady_state_from_s": per[i]["steady_state_from_s"]} for i, r in enumerate(runs)],
        "excluded_runs_note": "evaluation runs are never used here; see datasets/baseline/index.csv",
        "parameters": {"dt_s": runs[0].dt_s, "thermostat": p0["thermostat"], "defrost": p0["defrost"],
                       "energy": p0["energy"]},
        "units": {"durations": "s", "temperature": "°C", "rate": "K/h", "power": "W", "energy": "Wh"},
        "conventions": __doc__.split("Segment conventions:")[1].split("python -m")[0].strip(),
        "compressor": {
            "on_duration_s": {"normal_cycle": dist(cat("on_normal")), "post_defrost_recovery": dist(cat("on_post_defrost")),
                              "ended_by_defrost": dist(cat("on_interrupted"))},
            "off_duration_s": {"normal_cycle": dist(cat("off_normal")), "containing_defrost": dist(cat("off_with_defrost"))},
            "switches_per_hour": dist(cat("hours_switches")),
            "switches_per_hour_note": "transitions (ON->OFF and OFF->ON) per complete steady-state sim-hour",
            "duty_cycle_per_hour": dist(cat("hours_duty")),
            "duty_cycle_overall_steady": float(np.mean([p["duty_steady"] for p in per])),
            "duty_cycle_by_run": {p["run_id"]: p["duty_steady"] for p in per},
            "transitions_per_hour_by_run": {p["run_id"]: p["transitions_per_hour_steady"] for p in per},
        },
        "defrost": {
            "duration_s": dist(cat("defrost_duration")),
            "start_times_s": defrost_starts,
            "interval_between_starts_s": dist(intervals),
            "temperature_rise_during_defrost_c": dist(cat("defrost_rise")),
            "events": len(defrost_starts),
        },
        "power": {"levels": levels, "mean_w": float(power.mean())},
        "energy": {
            "daily_energy_wh": days,
            "daily_energy_wh_excluding_startup_day": dist(full_days),
            "daily_energy_note": "energy_wh_cumulative difference over each complete sim-day (0-24 h, 24-48 h, ...)",
        },
        "temperature": {
            "steady_state_c": dist(cat("temp_steady")),
            "steady_state_excluding_defrost_c": dist(cat("temp_steady_no_defrost")),
            "rate_of_change_10min_k_per_h": {s: dist(np.concatenate([p["rate"][s] for p in per]))
                                       for s in ("compressor_on", "compressor_off", "defrost")},
            "rate_note": "(T[t+10 min] - T[t]) / 10 min on REPORTED temperatures, only for windows inside one "
                         "state segment (compressor on / off / defrost), steady state. Noise adds "
                         "~sqrt(2)*sigma/10 min = ~0.85 K/h std",
        },
        "ground_truth": {
            "measurement_noise_c": dist(cat("noise_gt")),
            "note": "measured - true from ground_truth.csv (PC only; the Pi cannot observe this)",
        },
    }
    return stats, per


def plot_distributions(stats: dict[str, Any], per: list[dict[str, Any]], out: Path) -> Path:
    fig, axes = plt.subplots(1, 4, figsize=(15, 3.4))
    panels = [
        (np.concatenate([p["on_normal"] for p in per]) / 60, "compressor ON (normal cycles) [min]"),
        (np.concatenate([p["off_normal"] for p in per]) / 60, "compressor OFF (normal cycles) [min]"),
        (np.concatenate([p["hours_switches"] for p in per]), "switches per sim-hour"),
        (np.concatenate([[d["energy_wh"] for d in p["days"] if not d["includes_startup"]] for p in per]) / 1000,
         "daily energy, excl. start-up day [kWh]"),
    ]
    for ax, (v, label) in zip(axes, panels):
        if label.startswith("switches"):
            bins = np.arange(v.min() - 0.5, v.max() + 1.5) if v.size else 10
        else:
            bins = 20
        ax.hist(v, bins=bins, color=BLUE, edgecolor="white", linewidth=1.5)
        style(ax, "count")
        ax.set_xlabel(label, color=INK2, fontsize=9)
        ax.set_title(f"n = {v.size}", loc="left", fontsize=9, color=INK2)
    fig.suptitle("Baseline distributions: development runs " + ", ".join(r["run_id"] for r in stats["source_runs"])
                 + " (SIMULATED, received at Pi)", x=0.01, ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    out.mkdir(parents=True, exist_ok=True)
    path = out / "baseline_distributions.png"
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path


def summary_markdown(s: dict[str, Any]) -> str:
    c, d, e, t = s["compressor"], s["defrost"], s["energy"], s["temperature"]

    def row(name: str, x: dict[str, Any], scale: float = 1, nd: int = 1) -> str:
        if not x.get("n"):
            return f"| {name} | 0 | – | – | – | – | – |"
        f = lambda k: f"{x[k] / scale:.{nd}f}"  # noqa: E731
        return f"| {name} | {x['n']} | {f('mean')} | {f('std')} | {f('min')} | {f('p50')} | {f('p5')}–{f('p95')} | {f('max')} |"

    lines = ["| quantity | n | mean | std | min | median | p5–p95 | max |", "|---|---:|---:|---:|---:|---:|---:|---:|",
             row("compressor ON, normal cycle [min]", c["on_duration_s"]["normal_cycle"], 60),
             row("compressor ON, post-defrost recovery [min]", c["on_duration_s"]["post_defrost_recovery"], 60),
             row("compressor ON, ended by a defrost start [min]", c["on_duration_s"]["ended_by_defrost"], 60),
             row("compressor OFF, normal cycle [min]", c["off_duration_s"]["normal_cycle"], 60),
             row("compressor OFF, containing defrost [min]", c["off_duration_s"]["containing_defrost"], 60),
             row("switches per sim-hour", c["switches_per_hour"], 1, 2),
             row("duty cycle per sim-hour [%]", c["duty_cycle_per_hour"], 0.01),
             row("defrost duration [min]", d["duration_s"], 60),
             row("interval between defrost starts [h]", d["interval_between_starts_s"], 3600, 2),
             row("temperature rise during defrost [K]", d["temperature_rise_during_defrost_c"], 1, 2),
             row("daily energy, excl. start-up day [kWh]", e["daily_energy_wh_excluding_startup_day"], 1000, 3),
             row("temperature, steady state [°C]", t["steady_state_c"], 1, 2),
             row("temperature, steady, no defrost [°C]", t["steady_state_excluding_defrost_c"], 1, 2),
             row("dT/dt (10 min) compressor ON [K/h]", t["rate_of_change_10min_k_per_h"]["compressor_on"], 1, 1),
             row("dT/dt (10 min) compressor OFF [K/h]", t["rate_of_change_10min_k_per_h"]["compressor_off"], 1, 1),
             row("dT/dt (10 min) defrost [K/h]", t["rate_of_change_10min_k_per_h"]["defrost"], 1, 1),
             row("sensor noise, measured − true [°C] (ground truth)", s["ground_truth"]["measurement_noise_c"], 1, 3)]
    lv = ", ".join(f"{x['power_w']:g} W ({100 * x['fraction_of_time']:.1f} % of time; "
                   + "/".join(f"comp {st['compressor']} defrost {st['defrost']}" for st in x["states"]) + ")"
                   for x in s["power"]["levels"])
    lines += ["", f"Power levels: {lv}. Mean power {s['power']['mean_w']:.1f} W. "
              f"Overall steady-state duty cycle {100 * c['duty_cycle_overall_steady']:.1f} %."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--index", default=str(DEFAULT_INDEX))
    ap.add_argument("--out", default=str(DEFAULT_JSON))
    ap.add_argument("--fig-dir", default=str(DEFAULT_FIG_DIR))
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # markdown contains non-ASCII (°, −)
    runs = load_indexed_runs(Path(args.index), split="development")
    stats, per = compute(runs)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8", newline="\n")
    md = summary_markdown(stats)
    fig_dir = Path(args.fig_dir)
    fig = plot_distributions(stats, per, fig_dir)
    (fig_dir / "baseline_stats.md").write_text(
        f"# Baseline statistics (development runs: {', '.join(r.run_id for r in runs)})\n\n"
        f"Generated {stats['generated_utc']} from `{out.relative_to(REPO_ROOT).as_posix() if out.is_relative_to(REPO_ROOT) else out}`."
        " SIMULATED data, received at the Pi.\n\n" + md, encoding="utf-8", newline="\n")
    print(md)
    print(f"wrote {out}\nwrote {fig}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
