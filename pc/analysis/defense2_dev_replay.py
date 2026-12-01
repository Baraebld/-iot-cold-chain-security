"""Offline replay of the DEVELOPMENT experiments through the Pi detectors (Task 3.4, Defense 2 report).

For every development experiment in datasets/attacks/index.csv (evaluation experiments are never touched):
  1. on the Pi: raspberry_pi.tools.replay_detect over the experiment's time window in the Pi DB (same as Defense 1,
     pc/analysis/defense1_dev_replay.py), with the full raspberry_pi/config/detection.yaml
  2. alerts of the Defense 2 detectors (cycle_monitor, state_consistency) are classified in SIMULATED time against
     the labelled ground-truth windows of labels.csv: attack, ground_truth_override (controller manipulation) and
     scenario_fault (physical faults such as the stuck heater or short-cycling):
       inside     sim_time_s inside a labelled window
       after      within recovery_s after a window ends (the fridge recovering from the event, e.g. the long
                  compressor ON segment after a stuck heater: a real abnormal cycle caused by the event), or, for an
                  alert on a rolling window (evidence window_s), while that window still overlaps the event
       outside    everything else = FALSE POSITIVE (in a control without events: every alert)
     Alerts on a foreign run_id (e.g. a verbatim replay of another run) are counted separately.
  3. the Part 1 DEVELOPMENT baselines (datasets/baseline/index.csv, split development: 240 sim-h at 20-25 C ambient,
     incl. the start-up pull-down) are replayed the same way: event-free, so every Defense 2 alert is a false positive.
Output: experiments/results/defense2/dev_replay.json + dev_replay.md (+ the alert JSONL per experiment).

    python -m pc.analysis.defense2_dev_replay [--only <experiment_id> ...]
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any

from pc.analysis.defense1_dev_replay import INDEX, replay_on_pi
from shared.config_loader import REPO_ROOT
from shared.timeutil import parse_iso_z, to_iso_z, utc_now_iso

DEFENSE2 = ("cycle_monitor", "state_consistency")
OUT = REPO_ROOT / "experiments" / "results" / "defense2"
WINDOW_LABELS = ("attack", "ground_truth_override", "scenario_fault")


def windows(run_dir: Path, null_attack: bool) -> list[dict[str, Any]]:
    """Labelled ground-truth event windows in sim time (a control's null attack changes nothing: not an event)."""
    out = []
    for x in csv.DictReader((run_dir / "labels.csv").open(encoding="utf-8")):
        if x["label"] not in WINDOW_LABELS or not x["start_sim_s"] or (x["label"] == "attack" and null_attack):
            continue
        out.append({"label": x["label"], "type": x["attack_type"], "start_sim_s": float(x["start_sim_s"]),
                    "end_sim_s": float(x["end_sim_s"])})
    return out


def classify(alerts: list[dict[str, Any]], exp: str, wins: list[dict[str, Any]], recovery_s: float,
             detectors: tuple[str, ...] = DEFENSE2) -> dict[str, Any]:
    buckets: dict[str, Counter[str]] = {b: Counter() for b in ("inside", "after", "outside", "foreign_run")}
    delay: dict[str, float] = {}
    examples: dict[str, list[str]] = {"after": [], "outside": []}
    for a in alerts:
        if a["detector"] not in detectors:
            continue
        key = f"{a['type']}/{a['evidence']['kind']}"
        t = a.get("sim_time_s")
        if a.get("run_id") != exp or t is None:
            buckets["foreign_run"][key] += 1
            continue
        hit = [w for w in wins if w["start_sim_s"] <= t <= w["end_sim_s"]]
        if hit:
            b = "inside"
            delay.setdefault(key, t - min(w["start_sim_s"] for w in hit))
        elif any(w["end_sim_s"] < t <= w["end_sim_s"] + max(recovery_s, float(a["evidence"].get("window_s") or 0))
                 for w in wins):   # a rolling-window feature still contains the event until its window has passed
            b = "after"
        else:
            b = "outside"
        buckets[b][key] += 1
        if b in examples and len(examples[b]) < 5:
            examples[b].append(f"sim {t:.0f} s {key}: {a['reason']}")
    return {"inside_window": dict(buckets["inside"]), "after_window_recovery": dict(buckets["after"]),
            "outside_window_false_positive": dict(buckets["outside"]), "foreign_run_id": dict(buckets["foreign_run"]),
            "first_alert_after_window_start_sim_s": delay, "examples": examples}


def main(argv: list[str] | None = None, detectors: tuple[str, ...] = DEFENSE2, out: Path = OUT,
         name: str = "Defense 2", task: str = "3.4", module: str = "pc.analysis.defense2_dev_replay") -> int:
    OUT = out  # noqa: N806
    sub = out.name
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default="coldpi")
    ap.add_argument("--recovery-s", type=float, default=7200.0,
                    help="sim seconds after a labelled window counted as recovery (normal ON after a defrost is "
                         "<= 42 min; the pull-down after a 90 min stuck heater takes ~1-1.5 h)")
    ap.add_argument("--only", nargs="*", help="experiment ids (default: all development experiments)")
    args = ap.parse_args(argv)
    rows = [r for r in csv.DictReader(INDEX.open(encoding="utf-8")) if r["split"] == "development"]
    if args.only:
        rows = [r for r in rows if r["experiment_id"] in args.only]
    (OUT / "alerts").mkdir(parents=True, exist_ok=True)
    results, sim_h = [], {}
    for r in rows:
        exp = r["experiment_id"]
        d = REPO_ROOT / "datasets" / "attacks" / exp
        meta = json.loads((d / "metadata.json").read_text(encoding="utf-8"))
        sim_h[exp] = meta["simulation"]["duration_sim_s"] / 3600
        # PC-clock metadata -> Pi receive time (see defense1_dev_replay)
        co = meta.get("clock_offset") or {}
        offs = [v["offset_pi_minus_pc_s"] for v in (co.get("before"), co.get("after")) if v]
        off = timedelta(seconds=sum(offs) / len(offs) if offs else 0.0)
        since = to_iso_z(parse_iso_z(meta["started_utc"]) + off - timedelta(seconds=1))
        until = to_iso_z(parse_iso_z(meta["finished_utc"]) + off + timedelta(seconds=1))
        wins = windows(d, r["attack_type"] == "null_attack")
        local = OUT / "alerts" / f"{exp}.jsonl"
        summary = replay_on_pi(args.host, exp, since, until, local, sub=sub)
        alerts = [json.loads(x) for x in local.read_text(encoding="utf-8").splitlines() if x.strip()]
        c = classify(alerts, exp, wins, args.recovery_s, detectors)
        results.append({"experiment_id": exp, "role": r["role"], "attack_type": r["attack_type"], "mode": r["mode"],
                        "variant": r["variant"], "scenario_faults": r["scenario_faults"], "event_windows_sim": wins,
                        "sim_hours": sim_h[exp], "window_pi_clock": [since, until], "replay": summary, **c})
        print(f"{exp:38s} in={c['inside_window']} after={c['after_window_recovery']} "
              f"FP={c['outside_window_false_positive']} foreign={c['foreign_run_id']}")
    if not args.only:
        for b in csv.DictReader((REPO_ROOT / "datasets" / "baseline" / "index.csv").open(encoding="utf-8")):
            if b["split"] != "development":
                continue
            bid, d = b["run_id"], REPO_ROOT / "datasets" / "baseline" / b["run_id"]
            meta = json.loads((d / "run_metadata.json").read_text(encoding="utf-8"))
            co = json.loads((d / "clock_offset.json").read_text(encoding="utf-8"))
            offs = [v["offset_pi_minus_pc_s"] for v in (co.get("before"), co.get("after")) if v]
            off = timedelta(seconds=sum(offs) / len(offs) if offs else 0.0)
            since = to_iso_z(parse_iso_z(meta["started_utc"]) + off - timedelta(seconds=1))
            until = to_iso_z(parse_iso_z(meta["finished_utc"]) + off + timedelta(seconds=1))
            sim_h[bid] = meta["simulation"]["duration_sim_s"] / 3600 if "simulation" in meta else                 float(meta["duration_sim_s"]) / 3600
            local = OUT / "alerts" / f"{bid}.jsonl"
            summary = replay_on_pi(args.host, bid, since, until, local, sub=sub)
            alerts = [json.loads(x) for x in local.read_text(encoding="utf-8").splitlines() if x.strip()]
            c = classify(alerts, bid, [], args.recovery_s, detectors)
            results.append({"experiment_id": bid, "role": "baseline (Part 1)", "attack_type": "", "mode": "",
                            "variant": f"ambient {b['ambient_temperature_c']} C, start {b['initial_temperature_c']} C",
                            "scenario_faults": "", "event_windows_sim": [], "sim_hours": sim_h[bid],
                            "window_pi_clock": [since, until], "replay": summary, **c})
            print(f"{bid:38s} FP={c['outside_window_false_positive']} foreign={c['foreign_run_id']}")
    controls = [x for x in results if x["role"] in ("control", "baseline (Part 1)") and not x["event_windows_sim"]]
    n_fp = lambda x: sum(x["outside_window_false_positive"].values())  # noqa: E731
    fp_ctrl, h_ctrl = sum(n_fp(x) for x in controls), sum(x["sim_hours"] for x in controls)
    fp_all, h_all = sum(n_fp(x) for x in results), sum(x["sim_hours"] for x in results)
    report = {"generated_utc": utc_now_iso(), "task": f"{task} {name} development replay", "split": "development",
              "detectors": list(detectors),
              "data_origin": "simulated", "detection_config": "raspberry_pi/config/detection.yaml",
              "recovery_s": args.recovery_s,
              "false_positives": {"controls_without_events": [x["experiment_id"] for x in controls],
                                  "alerts_in_controls": fp_ctrl, "control_sim_hours": h_ctrl,
                                  "per_sim_hour_controls": fp_ctrl / h_ctrl if h_ctrl else None,
                                  "alerts_outside_windows_all_experiments": fp_all, "all_sim_hours": h_all,
                                  "per_sim_hour_all": fp_all / h_all if h_all else None},
              "experiments": results}
    (OUT / "dev_replay.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    fmt = lambda dd: ", ".join(f"{k.split('/')[1]} ×{v}" for k, v in sorted(dd.items())) or "–"  # noqa: E731
    lines = [f"# {name}: offline replay of the development experiments", "",
             f"Generated {report['generated_utc']} by `python -m {module}` "
             f"(config `raspberry_pi/config/detection.yaml`, recovery {args.recovery_s:g} sim-s). SIMULATED data.", "",
             f"False positives: **{fp_ctrl}** alerts in {h_ctrl:g} sim-h of event-free controls; **{fp_all}** outside "
             f"any labelled window in all {len(results)} development experiments ({h_all:g} sim-h).", "",
             "| Experiment | Role | Attack / fault | Inside window (first: sim-s after start) | After (recovery) | "
             "Outside (FP) |", "|---|---|---|---|---|---|"]
    for x in results:
        ins = ", ".join(f"{k.split('/')[1]} ×{v} ({x['first_alert_after_window_start_sim_s'][k]:.0f} s)"
                        for k, v in sorted(x["inside_window"].items())) or "–"
        ev = " ".join(s for s in (x["attack_type"], x["mode"], x["variant"]) if s)
        if x["scenario_faults"]:
            ev += f"; fault {x['scenario_faults']}"
        lines.append(f"| {x['experiment_id']} | {x['role']} | {ev} | {ins} | {fmt(x['after_window_recovery'])} | "
                     f"{fmt(x['outside_window_false_positive'])} |")
    (OUT / "dev_replay.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"FP: {fp_ctrl} in {h_ctrl:g} sim-h of controls; {fp_all} outside windows in {h_all:g} sim-h "
          f"-> {OUT / 'dev_replay.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
