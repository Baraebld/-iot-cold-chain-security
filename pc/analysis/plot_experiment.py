"""Plot one attack-dataset experiment (Task 2.5): ground truth vs what the Pi RECEIVED, attack interval shaded.

Four panels sharing the simulated-time axis:
  1. temperature: true temperature (ground truth), primary values received by the Pi on the device path
     (simulator, or rewritten by a substitute attack), and attacker-injected primary messages as dots
  2. controller: compressor / defrost, actual (ground truth) vs received
  3. power: actual vs received
  4. cumulative energy: actual vs received

"Received" = the Pi DB rows exported to <run_dir>/received/ (and received/foreign/<run_id>/ for replayed
payloads that carry another run_id) by the verification step. Each received row is joined to the message in
sent_messages.jsonl with identical payload, so it is drawn at the simulated time at which it was PUBLISHED
(a replayed message carries the old sim_time_s of the capture in its payload) and its source is known.
Shading: attack window (grey), scenario fault such as a stuck heater (hatched). All data SIMULATED.

    python -m pc.analysis.plot_experiment datasets/attacks/spoof-offset-sub
    python -m pc.analysis.plot_experiment --all          # every experiment in datasets/attacks/index.csv
Output: experiments/results/attacks/plots/<experiment_id>.png
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from pc.analysis.plot_attack import COLD_CHAIN_LIMIT_C, WINDOW_SHADE, _spans, _style  # noqa: E402
from pc.analysis.plot_run import BLUE, INK, INK2, ORANGE  # noqa: E402
from pc.attacks.verify_attack import FILES, SKIP_COLUMNS, _key, load_labels, load_sent  # noqa: E402
from shared.config_loader import REPO_ROOT  # noqa: E402

AQUA = "#00b894"  # categorical slot 3 (validated with blue/orange: CVD and normal-vision checks pass)
FAULT_HATCH = "#b8b8b8"
DATASET_DIR = REPO_ROOT / "datasets" / "attacks"
PLOT_DIR = REPO_ROOT / "experiments" / "results" / "attacks" / "plots"
DEVICE_PATH = ("simulator", "attacker_substitute")
TOPIC_FIELDS = {"primary": ("temperature_c",), "controller": ("compressor_reported", "defrost_reported"),
                "energy": ("power_w", "energy_wh_cumulative")}


def received(run_dir: Path) -> pd.DataFrame:
    """Pi DB rows of this run (own run_id and foreign run_ids), joined to the sent log.

    Columns: topic_name, source, step, send_sim_time_s, plus the value fields. Rows without a sent
    counterpart get source 'unmatched' (verify_attacks reports them; the dataset has none)."""
    meta = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    pending: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for r in load_sent(run_dir):
        if r["published"]:
            pending[_key(r["topic"], r["payload"])].append(r)
    rx = run_dir / "received"
    dirs = [rx] + sorted(p for p in (rx / "foreign").glob("*") if p.is_dir()) if (rx / "foreign").exists() else [rx]
    out: list[dict[str, Any]] = []
    for d in dirs:
        for f in FILES[:-1]:  # primary, controller, energy (not the invalid-message table)
            p = d / f
            if not p.exists():
                continue
            with p.open(encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh):
                    k = _key(row["topic"], {c: v for c, v in row.items() if c not in SKIP_COLUMNS})
                    match = pending[k].pop(0) if pending.get(k) else None
                    name = (match or {}).get("topic_name") or row["topic"].rsplit("/", 1)[-1]
                    rec = {"topic_name": name, "source": match["source"] if match else "unmatched",
                           "step": match["step"] if match else None,
                           "send_sim_time_s": match["sim_time_s"] if match else float(row["sim_time_s"])}
                    for fields in TOPIC_FIELDS.values():
                        for c in fields:
                            if row.get(c) not in (None, ""):
                                rec[c] = float(row[c])
                    out.append(rec)
    df = pd.DataFrame(out)
    df.attrs["run_id"] = meta["run_id"]
    return df


def _device_series(rx: pd.DataFrame, topic: str, field: str, steps: pd.Index) -> pd.Series:
    """Received device-path values of one field, indexed by simulator step (NaN where nothing arrived)."""
    if rx.empty:  # no Pi export (offline run)
        return pd.Series(np.nan, index=steps)
    sel = rx[(rx["topic_name"] == topic) & rx["source"].isin(DEVICE_PATH)]
    return sel.set_index("step")[field].reindex(steps) if len(sel) else pd.Series(np.nan, index=steps)


def _title(meta: dict[str, Any], split: str) -> str:
    a = meta["attack"]
    p = a.get("params") or {}
    variant = ", ".join(f"{k} {v}" for k, v in p.items() if k in ("variant", "value_c", "offset_c", "drift_c_per_h",
                                                                     "sequence", "report", "energy"))
    kind = "control (null attack)" if a["type"] == "null_attack" else f"{a['type']} / {a['mode']}" + (
        f" / {variant}" if variant else "")
    gt = "  GROUND TRUTH MODIFIED" if meta.get("ground_truth_modified") else ""
    return f"{meta['experiment_id']} [{split}] {kind}{gt}  (SIMULATED)"


def plot(run_dir: Path, out: Path | None = None, split: str | None = None) -> Path:
    meta = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    split = split or (meta.get("dataset") or {}).get("split", "?")
    g = pd.read_csv(run_dir / "ground_truth.csv").set_index("step")
    labels = load_labels(run_dir)
    rx = received(run_dir)
    t = g["sim_time_s"].to_numpy() / 3600
    dt_h = float(np.median(np.diff(t)))
    null = meta["attack"]["type"] == "null_attack"

    fig, axes = plt.subplots(4, 1, figsize=(11, 9.4), sharex=True,
                             gridspec_kw={"height_ratios": [2.6, 1.3, 1.2, 1.2], "hspace": 0.2})
    for lab in labels:
        s0, s1 = float(lab["start_sim_s"]) / 3600, float(lab["end_sim_s"]) / 3600
        for ax in axes:
            if lab["label"] == "attack":
                ax.axvspan(s0, s1, color=WINDOW_SHADE, linewidth=0, zorder=0)
            elif lab["label"] == "scenario_fault":
                ax.axvspan(s0, s1, facecolor="none", edgecolor=FAULT_HATCH, hatch="////", linewidth=0, zorder=0)

    # 1. temperature
    ax = axes[0]
    ax.plot(t, g["true_temperature_c"], color=BLUE, linewidth=1.5, label="true temperature (ground truth)")
    ax.plot(t, _device_series(rx, "primary", "temperature_c", g.index), color=ORANGE, linewidth=0.7, alpha=0.9,
            label="primary received by the Pi (device path)")
    inj = rx[(rx["topic_name"] == "primary") & (rx["source"] == "attacker_inject")] if not rx.empty else rx
    if len(inj):
        ax.scatter(inj["send_sim_time_s"] / 3600, inj["temperature_c"], s=14, color=AQUA, linewidths=0, zorder=3,
                   label=f"attacker-injected primary received ({len(inj)} msgs, at publish time)")
    ax.axhline(COLD_CHAIN_LIMIT_C, color=INK2, linewidth=0.7, linestyle=(0, (4, 3)), zorder=1)
    ax.text(1.005, COLD_CHAIN_LIMIT_C, f"{COLD_CHAIN_LIMIT_C:g} °C", transform=ax.get_yaxis_transform(),
            color=INK2, fontsize=8, va="center")
    _style(ax, "temperature [°C]")
    handles, names = ax.get_legend_handles_labels()
    if any(lab["label"] == "attack" for lab in labels):
        handles.append(Patch(facecolor=WINDOW_SHADE, edgecolor=FAULT_HATCH, linewidth=0.6))
        names.append("null-attack window (nothing sent)" if null else "attack window (labels.csv)")
    if any(lab["label"] == "scenario_fault" for lab in labels):
        handles.append(Patch(facecolor="white", edgecolor=FAULT_HATCH, hatch="////", linewidth=0.6))
        what = {"forced_defrost": "defrost heater stuck ON", "short_cycle": "compressor short-cycling",
                "degraded_compressor": "degraded compressor"}
        kinds = sorted({what.get(lab["attack_type"], lab["attack_type"]) for lab in labels
                        if lab["label"] == "scenario_fault"})
        names.append(f"scenario fault: {', '.join(kinds)} (physical, not an attack)")
    ax.legend(handles, names, loc="upper left", frameon=False, fontsize=8, labelcolor=INK, ncol=2)
    ymin, ymax = ax.get_ylim()
    ax.set_ylim(ymin, ymax + 0.28 * (ymax - ymin))  # room for the legend
    ax.set_title(_title(meta, split), loc="left", fontsize=10, color=INK)

    # 2. controller lanes
    ax = axes[1]
    lanes = [("compressor actual", g["compressor_actual"], BLUE),
             ("compressor received", _device_series(rx, "controller", "compressor_reported", g.index), ORANGE),
             ("defrost actual", g["defrost_actual"], BLUE),
             ("defrost received", _device_series(rx, "controller", "defrost_reported", g.index), ORANGE)]
    for i, (_, s, c) in enumerate(lanes):
        y = len(lanes) - 1 - i
        ax.broken_barh(_spans(t, s.fillna(0).to_numpy().astype(int), dt_h), (y - 0.35, 0.7), facecolors=c, linewidth=0)
    ax.set_yticks(range(len(lanes)))
    ax.set_yticklabels([n for n, _, _ in reversed(lanes)], fontsize=8.5)
    ax.set_ylim(-0.6, len(lanes) - 0.4)
    _style(ax, "ON (bar)")
    ax.grid(False)

    # 3. power, 4. energy
    for ax, field, ylabel, loc in ((axes[2], "power_w", "power [W]", "upper right"),
                                   (axes[3], "energy_wh_cumulative", "energy [Wh]", "upper left")):
        actual = g[field]
        recv = _device_series(rx, "energy", field, g.index)
        if field == "power_w":
            ax.step(t, actual, where="pre", color=BLUE, linewidth=1.2, label="actual")
            ax.step(t, recv, where="pre", color=ORANGE, linewidth=1.0, linestyle=(0, (4, 2)), label="received")
        else:
            ax.plot(t, actual, color=BLUE, linewidth=1.2, label="actual")
            ax.plot(t, recv, color=ORANGE, linewidth=1.0, linestyle=(0, (4, 2)), label="received")
        _style(ax, ylabel)
        ax.legend(loc=loc, frameon=False, fontsize=8.5, labelcolor=INK)
    axes[3].set_xlabel("simulated time [h]", color=INK2, fontsize=9)
    axes[3].set_xlim(t[0] - dt_h, t[-1])

    out = out or PLOT_DIR / f"{meta['experiment_id']}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=120, bbox_inches="tight")
    plt.close(fig)
    return out


def index_rows(index: Path = DATASET_DIR / "index.csv") -> list[dict[str, str]]:
    with index.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dirs", nargs="*")
    ap.add_argument("--all", action="store_true", help="every experiment listed in datasets/attacks/index.csv")
    args = ap.parse_args(argv)
    jobs = [(Path(d), None) for d in args.run_dirs]
    if args.all:
        jobs += [(DATASET_DIR / r["experiment_id"], r["split"]) for r in index_rows()]
    if not jobs:
        ap.error("give run directories or --all")
    for d, split in jobs:
        print(plot(d, split=split))
    return 0


if __name__ == "__main__":
    sys.exit(main())
