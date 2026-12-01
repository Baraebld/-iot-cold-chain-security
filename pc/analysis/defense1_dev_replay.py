"""Offline replay of the DEVELOPMENT experiments through the Pi detectors (Task 3.3, Defense 1 tuning report).

For every development experiment in datasets/attacks/index.csv (evaluation experiments are never touched):
  1. on the Pi: raspberry_pi.tools.replay_detect --db <Pi DB> --since <start> --until <end>  (time window, not run_id,
     so injected messages with a foreign run_id, e.g. a verbatim replay, are included)
  2. alerts of the Defense 1 detectors are split into: inside the labelled attack window (wall time, + grace_s) vs
     outside (false positives). For control experiments every Defense 1 alert is a false positive.
Output: experiments/results/defense1/dev_replay.json + dev_replay.md (+ the alert JSONL per experiment).

    python -m pc.analysis.defense1_dev_replay
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any

from shared.config_loader import REPO_ROOT
from shared.timeutil import parse_iso_z, to_iso_z, utc_now_iso

DEFENSE1 = ("reference_check", "timestamp_check", "sequence_check", "duplicate_check")
OUT = REPO_ROOT / "experiments" / "results" / "defense1"
INDEX = REPO_ROOT / "datasets" / "attacks" / "index.csv"


def ssh(host: str, cmd: str) -> str:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", host, cmd], capture_output=True, text=True, check=True,
                          timeout=1800).stdout


def replay_on_pi(host: str, exp: str, since: str, until: str, local: Path, sub: str = "defense1") -> str:
    remote = f"coldchain/data/exports/{sub}/{exp}.jsonl"
    out = ssh(host, f"mkdir -p ~/coldchain/data/exports/{sub} && cd ~/coldchain/app && ~/coldchain/venv/bin/python "
                    f"-m raspberry_pi.tools.replay_detect --db ~/coldchain/data/coldchain.db --since {since} "
                    f"--until {until} --quiet --out ~/{remote}")
    subprocess.run(["scp", "-q", "-B", f"{host}:{remote}", str(local)], check=True, timeout=600)
    return out.strip().splitlines()[0]


def classify(alerts: list[dict[str, Any]], windows: list[tuple[str, str]], grace_s: float,
             pre_s: float = 0.1) -> dict[str, Any]:
    # pre_s: PC->Pi clock-offset uncertainty (~5 ms) + the runner logs the label after the first attack publish
    w = [(parse_iso_z(a) - timedelta(seconds=pre_s), parse_iso_z(b) + timedelta(seconds=grace_s)) for a, b in windows]
    inside: Counter[str] = Counter()
    outside: Counter[str] = Counter()
    first_in: dict[str, str] = {}
    fp_examples: list[str] = []
    for a in alerts:
        if a["detector"] not in DEFENSE1:
            continue
        key = f"{a['detector']}/{a['type']}"
        t = parse_iso_z(a["timestamp"])
        if any(s <= t <= e for s, e in w):
            inside[key] += 1
            first_in.setdefault(key, a["timestamp"])
        else:
            outside[key] += 1
            if len(fp_examples) < 5:
                fp_examples.append(f"{a['timestamp']} {key}: {a['reason']}")
    return {"inside_window": dict(inside), "outside_window_false_positive": dict(outside),
            "first_inside": first_in, "fp_examples": fp_examples}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default="coldpi")
    ap.add_argument("--grace-s", type=float, default=2.0, help="wall seconds after the attack window still counted "
                                                             "as inside (2 s = 33 sim-min at speedup 1000)")
    ap.add_argument("--only", nargs="*", help="experiment ids (default: all development experiments)")
    args = ap.parse_args(argv)
    rows = [r for r in csv.DictReader(INDEX.open(encoding="utf-8")) if r["split"] == "development"]
    if args.only:
        rows = [r for r in rows if r["experiment_id"] in args.only]
    (OUT / "alerts").mkdir(parents=True, exist_ok=True)
    results = []
    for r in rows:
        exp = r["experiment_id"]
        d = REPO_ROOT / "datasets" / "attacks" / exp
        meta = json.loads((d / "metadata.json").read_text(encoding="utf-8"))
        # metadata/labels use the PC clock, receive_time the Pi clock: shift by the offset measured for this run
        # (Part 2: PC 2.96 s ahead). At speedup 1000 one wall second = 16.7 sim-min, so this matters.
        co = meta.get("clock_offset") or {}
        offs = [v["offset_pi_minus_pc_s"] for v in (co.get("before"), co.get("after")) if v]
        off = timedelta(seconds=sum(offs) / len(offs) if offs else 0.0)

        def pi(ts: str, extra: float = 0.0) -> str:
            return to_iso_z(parse_iso_z(ts) + off + timedelta(seconds=extra))

        # 1 s margin: the next experiment (e.g. the .r2 reproducibility repeat) starts ~1-2 s after `finished`
        since, until = pi(meta["started_utc"], -1.0), pi(meta["finished_utc"], 1.0)
        windows = [(pi(x["start_wall_utc"]), pi(x["end_wall_utc"]))
                   for x in csv.DictReader((d / "labels.csv").open(encoding="utf-8"))
                   if x["label"] == "attack" and x["start_wall_utc"]]
        local = OUT / "alerts" / f"{exp}.jsonl"
        summary = replay_on_pi(args.host, exp, since, until, local)
        alerts = [json.loads(x) for x in local.read_text(encoding="utf-8").splitlines() if x.strip()]
        c = classify(alerts, windows, args.grace_s)
        res = {"experiment_id": exp, "role": r["role"], "attack_type": r["attack_type"], "mode": r["mode"],
               "variant": r["variant"], "window_pi_clock": [since, until],
               "clock_offset_pi_minus_pc_s": off.total_seconds(), "attack_windows_wall": windows,
               "replay": summary, **c}
        results.append(res)
        print(f"{exp:38s} in={c['inside_window']} FP={c['outside_window_false_positive']}")
    report = {"generated_utc": utc_now_iso(), "task": "3.3 Defense 1 development replay", "split": "development",
              "detection_config": "raspberry_pi/config/detection.yaml", "grace_s": args.grace_s,
              "note": "Part 2 recordings contain no reference sensor messages: reference_check cannot compare "
                      "(and is not armed) on them; see docs/defenses.md.", "experiments": results}
    (OUT / "dev_replay.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    lines = ["# Defense 1: offline replay of the development experiments", "",
             f"Generated {report['generated_utc']} by `python -m pc.analysis.defense1_dev_replay` "
             f"(config `raspberry_pi/config/detection.yaml`, grace {args.grace_s:g} s wall).", "",
             "| Experiment | Role | Attack | Defense 1 alerts inside attack window | Outside window (false positives) |",
             "|---|---|---|---|---|"]
    for x in results:
        fmt = lambda d: ", ".join(f"{k.split('/')[1]} ×{v}" for k, v in sorted(d.items())) or "–"  # noqa: E731
        lines.append(f"| {x['experiment_id']} | {x['role']} | {x['attack_type']} {x['mode']} {x['variant']} | "
                     f"{fmt(x['inside_window'])} | {fmt(x['outside_window_false_positive'])} |")
    (OUT / "dev_replay.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"-> {OUT / 'dev_replay.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
