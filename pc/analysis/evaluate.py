"""Task 3.7: evaluation of the detection system on the HELD-OUT evaluation experiments.

    .\\.venv\\Scripts\\python.exe -m pc.analysis.evaluate --split eval [--refresh]

Definitions: docs/evaluation.md. Outputs in experiments/results/evaluation/:
  metrics.csv            per level (event / window) x defense set x attack class: recall, precision, F1, FPR,
                         latency median / p95, counts
  events.csv             every labelled event x defense set: detected, first alert, latency
  results.md             all tables (no defense, each defense alone, combined, spoofing split, failure cases, Pi CPU/RAM)
  confusion_window.png   window-level confusion matrices (one per defense set)
  detection_matrix.png   event-level detected / total per attack class and defense set
  latency.png            detection latency per event, per attack class and defense set
  alerts/                replayed alerts per experiment (cache; --refresh replays on the Pi again)

Steps:
  0. freeze check: raspberry_pi/config/detection.yaml, the threshold JSONs and the detector code must equal the
     tag detection-frozen-3.7 (made before any evaluation data was opened). Otherwise the tool stops.
  1. every evaluation experiment (datasets/attacks/index.csv split evaluation) and evaluation baseline
     (datasets/baseline/index.csv) is replayed on the Pi through the frozen detection config
     (raspberry_pi.tools.replay_detect over its Pi-DB time window; CPU time and peak RSS of the replay measured).
  2. reference sensor: the DHT11-unplug and NodeMCU-power-off tests and the spoof overlay on the reference-coupled run
     coupled-001 (both Task 3.3, DEVELOPMENT data by owner decision; reported separately, never in "overall").
  3. scoring at the attack-event level and the fixed-window level; no defense / each defense / combined.
All refrigerator data is SIMULATED; the DHT11 data in step 2 is PHYSICAL.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import json
import statistics
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "experiments" / "results" / "evaluation"
INDEX = REPO / "datasets" / "attacks" / "index.csv"
BASELINES = REPO / "datasets" / "baseline" / "index.csv"
TAG = "detection-frozen-3.7"
FROZEN_FILES = ["raspberry_pi/config/detection.yaml", "datasets/processed/baseline_stats.json",
                "datasets/processed/reference_agreement.json", "datasets/processed/energy_baseline.json"]
FROZEN_DIRS = ["raspberry_pi/detection", "raspberry_pi/alerts", "raspberry_pi/config"]

DEFENSES: dict[str, tuple[str, ...]] = {
    "D1 sensor integrity": ("reference_check", "timestamp_check", "sequence_check", "duplicate_check"),
    "D2 compressor / state": ("cycle_monitor", "state_consistency"),
    "D3 energy": ("energy_monitor",),
}
DEFENSES["combined"] = tuple(d for v in DEFENSES.values() for d in v)
SETS = ["none", *DEFENSES]
NOT_SECURITY = {"heartbeat", "reference_available", "reference_time_unsynced", "detector_health"}
INTEGRITY = {"reference_disagreement", "state_consistency", "stale_timestamp", "sequence_anomaly", "duplicate_payload",
             "replay_segment"}
ACCEPT: dict[str, set[str]] = {   # alert types that count as a correct detection of the class (docs/evaluation.md)
    "spoofing": INTEGRITY,
    "replay": INTEGRITY,
    "controller manipulation": {"state_consistency", "cycle_anomaly", "power_state_mismatch",
                                "energy_telemetry_invalid", "high_consumption", "continuous_consumption",
                                "energy_accumulation"},
    "abnormal compressor cycle": {"cycle_anomaly", "state_consistency", "power_state_mismatch"},
    "abnormal energy": {"high_consumption", "continuous_consumption", "energy_accumulation",
                        "energy_telemetry_invalid", "cycle_anomaly", "power_state_mismatch"},
    "reference disconnected": {"reference_unavailable"},
}
CLASS_OF = {"temperature_spoofing": "spoofing", "replay": "replay", "controller_manipulation": "controller manipulation",
            "short_cycle": "abnormal compressor cycle", "forced_defrost": "abnormal compressor cycle",
            "degraded_compressor": "abnormal energy"}
CLASSES = ["normal", "spoofing", "replay", "controller manipulation", "abnormal compressor cycle", "abnormal energy"]
MAP_TOL_SIM_S = 100.0     # wall-mapped alerts: clock-offset uncertainty (0.1 s wall at speedup 1000), as pre_s in 3.3
GRACE_SIM_S = 7200.0      # sim-s after an event still attributed to it (recovery; same as the development replays)
WINDOW_SIM_S = 600.0      # window-level unit (10 sim-min = 60 messages per topic)
DISCONNECT_WINDOW = ("2026-12-01T02:16:00.000Z", "2026-12-01T02:22:00.000Z")   # Task 3.3 live test (development)
DISCONNECT_GRACE_S = 60.0
DISCONNECT_WINDOW_S = 30.0
OVERLAY_OFFSETS = [0, 1, -1, 1.5, -1.5, 2, -2, 2.5, -2.5, 3, -3, 4, -4, 5, -5]
COLORS = {"D1 sensor integrity": "#257de0", "D2 compressor / state": "#f47230", "D3 energy": "#00b894",
          "combined": "#f2a600"}
TEXT, TEXT2 = "#191919", "#666666"

RUSAGE_WRAPPER = """
import json, resource, runpy, sys, time
t0 = time.perf_counter()
sys.argv = ['replay_detect'] + sys.argv[1:]
try:
    runpy.run_module('raspberry_pi.tools.replay_detect', run_name='__main__', alter_sys=True)
except SystemExit:
    pass
r = resource.getrusage(resource.RUSAGE_SELF)
print('RUSAGE ' + json.dumps({'user_s': r.ru_utime, 'sys_s': r.ru_stime, 'max_rss_mb': r.ru_maxrss / 1024,
                              'wall_s': time.perf_counter() - t0}))
"""


# ------------------------------------------------------------------------------------------------ helpers

def t(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def q(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 3)


def ratio(a: float, b: float) -> float | None:
    return round(a / b, 4) if b else None


def f1(p: float | None, r: float | None) -> float | None:
    return round(2 * p * r / (p + r), 4) if p is not None and r is not None and p + r > 0 else (
        0.0 if p is not None and r is not None else None)


def ssh(host: str, cmd: str, stdin: str | None = None) -> str:
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", host, cmd], input=stdin, capture_output=True, text=True,
                       timeout=3600)
    if r.returncode != 0:
        raise RuntimeError(f"ssh {cmd[:80]}...: {r.stderr[-1500:]}")
    return r.stdout


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


# ------------------------------------------------------------------------------------------------ 0. freeze

def check_frozen(host: str | None) -> dict[str, Any]:
    tag = subprocess.run(["git", "rev-parse", f"{TAG}^{{commit}}"], cwd=REPO, capture_output=True, text=True)
    if tag.returncode != 0:
        raise SystemExit(f"freeze tag {TAG} not found: the detection config must be frozen before evaluation")
    diff = subprocess.run(["git", "diff", "--name-only", tag.stdout.strip(), "--", *FROZEN_FILES, *FROZEN_DIRS],
                          cwd=REPO, capture_output=True, text=True).stdout.split()
    if diff:
        raise SystemExit(f"detection config / detector code changed since {TAG}: {diff}. Evaluation refused.")
    hashes = {f: sha256(REPO / f) for f in FROZEN_FILES}
    pi_hash = None
    if host:
        pi_hash = ssh(host, "sha256sum ~/coldchain/app/raspberry_pi/config/detection.yaml").split()[0]
        if pi_hash != hashes[FROZEN_FILES[0]]:
            raise SystemExit("the Pi runs a different detection.yaml than the frozen one. Deploy first.")
    return {"tag": TAG, "commit": tag.stdout.strip(), "sha256": hashes, "pi_detection_yaml_sha256": pi_hash}


# ------------------------------------------------------------------------------------------------ 1. data

def experiments() -> list[dict[str, Any]]:
    out = []
    for r in csv.DictReader(INDEX.open(encoding="utf-8")):
        if r["split"] != "evaluation":
            continue
        d = REPO / "datasets" / "attacks" / r["experiment_id"]
        meta = json.loads((d / "metadata.json").read_text(encoding="utf-8"))
        co = meta.get("clock_offset") or {}
        offs = [v["offset_pi_minus_pc_s"] for v in (co.get("before"), co.get("after")) if v]
        events = []
        for lab in csv.DictReader((d / "labels.csv").open(encoding="utf-8")):
            if lab["label"] == "ground_truth_override" or not lab["start_sim_s"]:
                continue   # the override is the physical side of the same controller attack
            if lab["label"] == "attack" and lab["attack_type"] == "null_attack":
                continue
            events.append({"type": lab["attack_type"], "class": CLASS_OF[lab["attack_type"]],
                           "start": float(lab["start_sim_s"]), "end": float(lab["end_sim_s"]),
                           "label": lab["label"]})
        cls = events[0]["class"] if events else "normal"
        out.append({"id": r["experiment_id"], "dir": d, "role": r["role"], "attack_type": r["attack_type"],
                    "mode": r["mode"], "variant": r["variant"], "class": cls, "events": events,
                    "duration": float(meta["simulation"]["duration_sim_s"]), "speedup": meta["simulation"]["speedup"],
                    "started": meta["started_utc"], "finished": meta["finished_utc"],
                    "offset": sum(offs) / len(offs) if offs else 0.0})
    for b in csv.DictReader(BASELINES.open(encoding="utf-8")):
        if b["split"] != "evaluation":
            continue
        d = REPO / "datasets" / "baseline" / b["run_id"]
        meta = json.loads((d / "run_metadata.json").read_text(encoding="utf-8"))
        co = json.loads((d / "clock_offset.json").read_text(encoding="utf-8"))
        offs = [v["offset_pi_minus_pc_s"] for v in (co.get("before"), co.get("after")) if v]
        dur = (meta.get("simulation") or {}).get("duration_sim_s") or meta.get("duration_sim_s")
        out.append({"id": b["run_id"], "dir": d, "role": "baseline", "attack_type": "", "mode": "",
                    "variant": f"ambient {b['ambient_temperature_c']} C", "class": "normal", "events": [],
                    "duration": float(dur), "speedup": float(b["speedup"]), "started": meta["started_utc"],
                    "finished": meta["finished_utc"], "offset": sum(offs) / len(offs) if offs else 0.0})
    return out


def replay(host: str, name: str, args: str, refresh: bool) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    local = OUT / "alerts" / f"{name}.jsonl"
    meta_f = OUT / "alerts" / f"{name}.replay.json"
    if refresh or not local.exists() or not meta_f.exists():
        remote = f"coldchain/data/exports/evaluation/{name}.jsonl"
        out = ssh(host, f"mkdir -p ~/coldchain/data/exports/evaluation && cd ~/coldchain/app && "
                        f"~/coldchain/venv/bin/python - {args} --quiet --out ~/{remote}", stdin=RUSAGE_WRAPPER)
        lines = out.strip().splitlines()
        info = json.loads(next(x for x in lines if x.startswith("RUSAGE "))[7:])
        summary = next(x for x in lines if x.startswith("replayed "))
        info.update(summary=summary, messages=int(summary.split()[1]))
        local.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["scp", "-q", "-B", f"{host}:{remote}", str(local)], check=True, timeout=600)
        meta_f.write_text(json.dumps(info, indent=1), encoding="utf-8", newline="\n")
    alerts = [json.loads(x) for x in local.read_text(encoding="utf-8").splitlines() if x.strip()]
    return alerts, json.loads(meta_f.read_text(encoding="utf-8"))


class SimClock:
    """Maps a Pi-clock alert time to the experiment's sim time (ground_truth.csv wall_time is PC clock)."""

    def __init__(self, exp: dict[str, Any]) -> None:
        self.w, self.s = [], []
        for row in csv.DictReader((exp["dir"] / "ground_truth.csv").open(encoding="utf-8")):
            self.w.append(t(row["wall_time"]) + exp["offset"])
            self.s.append(float(row["sim_time_s"]))

    def __call__(self, pi_iso: str) -> float:
        x = t(pi_iso)
        i = bisect.bisect_left(self.w, x)
        if i <= 0:
            return self.s[0] - (self.w[0] - x) * 1000
        if i >= len(self.w):
            return self.s[-1] + (x - self.w[-1]) * 1000
        w0, w1, s0, s1 = self.w[i - 1], self.w[i], self.s[i - 1], self.s[i]
        return s0 + (s1 - s0) * (x - w0) / (w1 - w0) if w1 > w0 else s1


def alert_sim(a: dict[str, Any], exp_id: str, clock: SimClock) -> tuple[float, bool]:
    """(sim time used for scoring, mapped_from_wall). Alerts of a foreign run_id (verbatim/retimed replay carries the
    replayed run's run_id and sim_time) are placed by their Pi receive time."""
    if a.get("run_id") == exp_id and a.get("sim_time_s") is not None:
        return float(a["sim_time_s"]), False
    return clock(a["timestamp"]), True


# ------------------------------------------------------------------------------------------------ 2. scoring

def score_experiment(exp: dict[str, Any], alerts: list[dict[str, Any]], clock: SimClock | None,
                     grace: float = GRACE_SIM_S, wsize: float = WINDOW_SIM_S,
                     sim_of: Any = None) -> dict[str, Any]:
    """Event- and window-level scoring of one experiment for every defense set."""
    sec = [a for a in alerts if a["type"] not in NOT_SECURITY]
    placed = []
    for a in sec:
        s, mapped = sim_of(a) if sim_of else alert_sim(a, exp["id"], clock)
        win = float((a.get("evidence") or {}).get("window_s") or 0)
        placed.append((s, mapped, win, a))
    res: dict[str, Any] = {"events": {}, "fp": {}, "other_in_window": {}, "windows": {}, "fp_examples": {}}
    evs = exp["events"]
    n_win = int(-(-exp["duration"] // wsize))
    pos_w = {k for e in evs for k in range(n_win) if k * wsize < e["end"] and (k + 1) * wsize > e["start"]}
    grace_w = {k for e in evs for k in range(n_win) if k not in pos_w and k * wsize < e["end"] + grace
               and (k + 1) * wsize > e["end"]}
    for name in SETS:
        dets = DEFENSES.get(name, ())
        mine = [p for p in placed if p[3]["detector"] in dets]
        ev_rows = []
        attributed: set[int] = set()
        for e in evs:
            ok = [p for p in mine if e["start"] - (MAP_TOL_SIM_S if p[1] else 0) <= p[0] <= e["end"] + max(grace, p[2])
                  and p[3]["type"] in ACCEPT[e["class"]]]
            for p in ok:
                attributed.add(id(p[3]))
            first = min(ok, key=lambda p: p[0]) if ok else None
            ev_rows.append({"detected": bool(ok), "tp_alerts": len(ok),
                            "latency_sim_s": round(max(0.0, first[0] - e["start"]), 1) if first else None,
                            "detected_during_event": bool(first) and first[0] <= e["end"],
                            "first_alert": f"{first[3]['detector']}/{first[3]['type']}" if first else None,
                            "first_alert_mapped_from_wall": first[1] if first else None,
                            "detectors": sorted({p[3]["detector"] for p in ok}),
                            "types": dict(Counter(p[3]["type"] for p in ok))})
        fp, other = [], []
        for p in mine:
            if id(p[3]) in attributed:
                continue
            inside = any(e["start"] - (MAP_TOL_SIM_S if p[1] else 0) <= p[0] <= e["end"] + max(grace, p[2])
                         for e in evs)
            (other if inside else fp).append(p)
        res["events"][name] = ev_rows
        res["fp"][name] = len(fp)
        res["other_in_window"][name] = dict(Counter(f"{p[3]['detector']}/{p[3]['type']}" for p in other))
        res["fp_examples"][name] = [f"sim {p[0]:.0f} s {p[3]['detector']}/{p[3]['type']}: {p[3]['reason'][:120]}"
                                    for p in fp[:4]]
        # window of each alert; a wall-mapped alert just before an event start (clock uncertainty) goes to the start
        def win_of(p: tuple[Any, ...]) -> int:
            s = p[0]
            for e in evs:
                if p[1] and e["start"] - MAP_TOL_SIM_S <= s < e["start"]:
                    s = e["start"]
            return int(s // wsize)
        fp_ids = {id(p[3]) for p in fp}
        alerted = {win_of(p) for p in mine if 0 <= p[0] < n_win * wsize}
        fp_win = {win_of(p) for p in mine if id(p[3]) in fp_ids and 0 <= p[0] < n_win * wsize}
        # negative windows whose only alerts belong to an event (grace / rolling window still covering it): excluded
        excl = (grace_w | (alerted - fp_win)) - pos_w
        tp = len(pos_w & alerted)
        fn = len(pos_w - alerted)
        neg = set(range(n_win)) - pos_w - excl
        fpw = len(neg & fp_win)
        res["windows"][name] = {"tp": tp, "fn": fn, "fp": fpw, "tn": len(neg) - fpw, "excluded_grace": len(excl)}
    return res


def aggregate(rows: list[tuple[dict[str, Any], dict[str, Any]]], label: str) -> list[dict[str, Any]]:
    """metrics.csv rows for one class (rows = (experiment, scored) of that class)."""
    out = []
    sim_h = sum(e["duration"] for e, _ in rows) / 3600
    for name in SETS:
        evs = [(e, ev, r) for e, sc in rows for ev, r in zip(e["events"], sc["events"][name])]
        n, det = len(evs), sum(r["detected"] for _, _, r in evs)
        during = sum(r.get("detected_during_event", False) for _, _, r in evs)
        tp_alerts = sum(r["tp_alerts"] for _, _, r in evs)
        fp_alerts = sum(sc["fp"][name] for _, sc in rows)
        lat = [r["latency_sim_s"] for _, _, r in evs if r["latency_sim_s"] is not None]
        rec = ratio(det, n)
        prec = ratio(tp_alerts, tp_alerts + fp_alerts) if (tp_alerts + fp_alerts) else (None if name == "none" else None)
        out.append({"level": "event", "defense": name, "class": label, "experiments": len(rows),
                    "sim_hours": round(sim_h, 1), "events": n, "detected": det, "recall": rec,
                    "detected_during_event": during, "recall_during_event": ratio(during, n),
                    "tp_alerts": tp_alerts, "fp_alerts": fp_alerts, "precision": prec, "f1": f1(prec, rec),
                    "fpr": None, "fp_per_24_sim_h": round(24 * fp_alerts / sim_h, 3) if sim_h else None,
                    "latency_median_sim_s": q(lat, 50), "latency_p95_sim_s": q(lat, 95),
                    "tp": None, "fp": None, "fn": None, "tn": None})
        w = Counter()
        for _, sc in rows:
            w.update(sc["windows"][name])
        wp, wr = ratio(w["tp"], w["tp"] + w["fp"]), ratio(w["tp"], w["tp"] + w["fn"])
        out.append({"level": "window", "defense": name, "class": label, "experiments": len(rows),
                    "sim_hours": round(sim_h, 1), "events": n, "detected": None, "recall": wr,
                    "detected_during_event": None, "recall_during_event": None, "tp_alerts": None,
                    "fp_alerts": None, "precision": wp, "f1": f1(wp, wr), "fpr": ratio(w["fp"], w["fp"] + w["tn"]),
                    "fp_per_24_sim_h": None, "latency_median_sim_s": None, "latency_p95_sim_s": None,
                    "tp": w["tp"], "fp": w["fp"], "fn": w["fn"], "tn": w["tn"]})
    return out


# ------------------------------------------------------------------------------------------------ 3. extras

def operator_view(exp: dict[str, Any]) -> dict[str, Any] | None:
    """What the operator sees without any defense (reported values) vs what really happened (ground truth)."""
    if not exp["events"]:
        return None
    e = exp["events"][0]
    rows = [r for r in csv.DictReader((exp["dir"] / "ground_truth.csv").open(encoding="utf-8"))
            if e["start"] < float(r["sim_time_s"]) <= e["end"]]
    if not rows:
        return None
    f = lambda k: [float(r[k]) for r in rows if r.get(k) not in (None, "")]  # noqa: E731
    true, rep = f("true_temperature_c"), f("reported_temperature_c")
    dt_min = (float(rows[1]["sim_time_s"]) - float(rows[0]["sim_time_s"])) / 60 if len(rows) > 1 else 10 / 60
    diff = [abs(a - b) for a, b in zip(rep, true)]
    inj: list[float] = []
    sent = exp["dir"] / "sent_messages.jsonl"
    if exp["mode"] == "inject" and sent.exists():
        by_step = {int(r["step"]): float(r["true_temperature_c"]) for r in rows}
        diff = []   # inject: the attack is the injected stream (the device's own stream stays honest)
        for line in sent.open(encoding="utf-8"):
            if '"attacker_inject"' not in line:
                continue
            m = json.loads(line)
            if m["topic_name"] == "primary" and "temperature_c" in m["payload"]:
                inj.append(float(m["payload"]["temperature_c"]))
                if m["step"] in by_step:
                    diff.append(abs(float(m["payload"]["temperature_c"]) - by_step[m["step"]]))
    st = [(r["compressor_actual"], r["defrost_actual"]) != (r["reported_compressor"], r["reported_defrost"])
          for r in rows if r.get("reported_compressor") not in (None, "")]
    p, rp = f("power_w"), f("reported_power_w")
    e_true = float(rows[-1]["energy_wh_cumulative"]) - float(rows[0]["energy_wh_cumulative"])
    e_rep = (float(rows[-1]["reported_energy_wh_cumulative"]) - float(rows[0]["reported_energy_wh_cumulative"])
             if rows[0].get("reported_energy_wh_cumulative") not in (None, "") else None)
    return {"experiment": exp["id"], "class": exp["class"], "event": e["type"],
            "window_sim_h": round((e["end"] - e["start"]) / 3600, 2),
            "true_temp_c": [round(min(true), 2), round(max(true), 2)],
            "reported_temp_c": [round(min(rep), 2), round(max(rep), 2)] if rep else None,
            "true_min_above_8c": round(sum(x > 8 for x in true) * dt_min, 1),
            "reported_min_above_8c": round(sum(x > 8 for x in rep) * dt_min, 1) if rep else None,
            "abs_reported_minus_true_c_median": q(diff, 50), "abs_reported_minus_true_c_max": q(diff, 100),
            "share_above_2_5c": ratio(sum(x > 2.5 for x in diff), len(diff)) if diff else None,
            "injected_temp_c": [round(min(inj), 2), round(max(inj), 2)] if inj else None,
            "injected_messages": len(inj),
            "state_misreported_share": ratio(sum(st), len(st)) if st else None,
            "power_true_mean_w": round(statistics.fmean(p), 1) if p else None,
            "power_reported_mean_w": round(statistics.fmean(rp), 1) if rp else None,
            "energy_true_wh": round(e_true, 1), "energy_reported_wh": round(e_rep, 1) if e_rep is not None else None}


def disconnect_case(host: str, refresh: bool) -> dict[str, Any]:
    """Task 3.3 live test (DEVELOPMENT data): DHT11 data wire pulled, then NodeMCU USB unplugged."""
    since, until = DISCONNECT_WINDOW
    day = since[:10].replace("-", "")
    name = "disconnect-test-2026-12-01"
    excerpt = f"coldchain/data/exports/evaluation/{name}.input.jsonl"
    if refresh or not (OUT / "alerts" / f"{name}.jsonl").exists():
        # copy the window's lines of the detect input log (read-only); the log has one corrupt NUL line from the power
        # loss of 2026-12-01 ~04:3x (outside the window), which the replay tool cannot parse
        filt = (f"import json,sys\nn=bad=0\nout=open(sys.argv[2],'w')\nfor l in open(sys.argv[1],'rb'):\n"
                f"    try: r=json.loads(l)\n    except ValueError: bad+=1; continue\n"
                f"    if '{since}'<=r.get('receive_time','')<='{until}': out.write(json.dumps(r)+chr(10)); n+=1\n"
                f"print('excerpt', n, 'lines,', bad, 'corrupt lines skipped')\n")
        print(ssh(host, f"mkdir -p ~/coldchain/data/exports/evaluation && python3 - "
                        f"~/coldchain/data/detect/detect_input_{day}.jsonl ~/{excerpt}", stdin=filt).strip())
    alerts, info = replay(host, name, f"--input ~/{excerpt} --since {since} --until {until}", refresh)
    cache = OUT / "alerts" / "disconnect-test-2026-12-01.reference.json"
    if refresh or not cache.exists():
        raw = ssh(host, f"cd ~/coldchain/app && ~/coldchain/venv/bin/python -m raspberry_pi.tools.edge_query "
                        f"--since {since} --until {until} --no-messages")
        cache.write_text(json.dumps(json.loads(raw)["reference"]), encoding="utf-8", newline="\n")
    ref = json.loads(cache.read_text(encoding="utf-8"))   # [receive, seq, boot, ts, temp, status]
    t0 = t(since)
    events = []
    bad = [r for r in ref if r[5] != "ok"]
    if bad:
        after = [r for r in ref if r[0] > bad[-1][0] and r[5] == "ok"]
        events.append({"type": "dht11_data_wire_pulled", "class": "reference disconnected",
                       "start": t(bad[0][0]) - t0, "end": (t(after[0][0]) if after else t(until)) - t0,
                       "label": "physical test"})
    for a, b in zip(ref, ref[1:]):
        if t(b[0]) - t(a[0]) > 30:
            events.append({"type": "nodemcu_power_off", "class": "reference disconnected",
                           "start": t(a[0]) - t0 + 10, "end": t(b[0]) - t0, "label": "physical test"})
    exp = {"id": "disconnect-test", "events": events, "duration": t(until) - t0, "class": "reference disconnected"}
    sc = score_experiment(exp, alerts, None, grace=DISCONNECT_GRACE_S, wsize=DISCONNECT_WINDOW_S,
                          sim_of=lambda a: (t(a["timestamp"]) - t0, False))
    spoofish = [a for a in alerts if a["type"] in INTEGRITY]
    return {"events": events, "scored": sc, "replay": info,
            "alerts": [f"{a['timestamp'][11:19]} {a['detector']}/{a['type']} ({a['severity']})" for a in alerts
                       if a["type"] != "heartbeat"],
            "integrity_alerts_during_test": len(spoofish), "exp": exp}


def spoof_overlay(host: str, refresh: bool) -> dict[str, Any]:
    local = OUT / "alerts" / "spoof_overlay_coupled-001.json"
    if refresh or not local.exists():
        remote = "coldchain/data/exports/evaluation/spoof_overlay_coupled-001.json"
        ssh(host, f"mkdir -p ~/coldchain/data/exports/evaluation && cd ~/coldchain/app && ~/coldchain/venv/bin/python "
                  f"-m raspberry_pi.tools.spoof_overlay --run-id coupled-001 --start-min 30 --duration-min 60 "
                  f"--offsets {' '.join(str(o) for o in OVERLAY_OFFSETS)} --out ~/{remote}")
        subprocess.run(["scp", "-q", "-B", f"{host}:{remote}", str(local)], check=True, timeout=600)
    return json.loads(local.read_text(encoding="utf-8"))


def live_resources() -> dict[str, Any] | None:
    p = REPO / "experiments" / "results" / "edge" / "edge_summary.json"
    if not p.exists():
        return None
    s = json.loads(p.read_text(encoding="utf-8"))
    return {"source": "experiments/results/edge/edge_summary.json (Task 3.6 live session)",
            "load_test": [{k: r[k] for k in ("rate_msg_s", "dropped_detect", "detect_cpu_pct_mean", "detect_cpu_pct_max",
                                             "detect_rss_mb_max", "ingest_cpu_pct_mean", "mosquitto_cpu_pct_mean",
                                             "probe_processing_latency_max_s")} for r in s["load_test"]],
            "session": s["resources_session"]}


# ------------------------------------------------------------------------------------------------ 4. plots

def plots(metrics: list[dict[str, Any]], events: list[dict[str, Any]]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.size": 9, "text.color": TEXT, "axes.labelcolor": TEXT, "xtick.color": TEXT2,
                         "ytick.color": TEXT2, "axes.edgecolor": "#c8c8c8", "font.family": "DejaVu Sans"})
    blues = matplotlib.colors.LinearSegmentedColormap.from_list("seq", ["#ffffff", "#cce3fd", "#6aabf1", "#2370cd",
                                                                        "#0e3d7e"])
    # window-level confusion matrices, overall (held-out simulated experiments)
    names = list(DEFENSES)
    fig, axs = plt.subplots(1, len(names), figsize=(3.0 * len(names), 3.1))
    for ax, name in zip(axs, names):
        m = next(x for x in metrics if x["level"] == "window" and x["defense"] == name and x["class"] == "overall")
        mat = [[m["tp"], m["fn"]], [m["fp"], m["tn"]]]
        vmax = max(max(r) for r in mat) or 1
        ax.imshow([[v / vmax for v in r] for r in mat], cmap=blues, vmin=0, vmax=1)
        for i in range(2):
            for j in range(2):
                v = mat[i][j]
                ax.text(j, i, f"{v}", ha="center", va="center", fontsize=11,
                        color="#ffffff" if v / vmax > 0.55 else TEXT)
        ax.set_xticks([0, 1], ["alert", "no alert"])
        ax.set_yticks([0, 1], ["attack /\nfault", "normal"])
        ax.set_title(f"{name}\nrecall {m['recall']:.3f}, FPR {m['fpr']:.3f}", fontsize=9, color=TEXT)
        ax.tick_params(length=0)
        for s in ax.spines.values():
            s.set_visible(False)
    fig.suptitle("Window level (10 sim-min windows), held-out evaluation experiments. Rows: label, columns: system",
                 fontsize=9, color=TEXT2)
    fig.tight_layout()
    fig.savefig(OUT / "confusion_window.png", dpi=160)
    plt.close(fig)

    # event-level detected / total
    classes = [c for c in CLASSES if c != "normal"] + ["reference disconnected (dev)"]
    sets = ["none", *DEFENSES]
    fig, ax = plt.subplots(figsize=(7.6, 3.6))
    grid = []
    for c in classes:
        row = []
        for s in sets:
            m = next((x for x in metrics if x["level"] == "event" and x["defense"] == s and x["class"] == c), None)
            row.append((m["detected"], m["events"]) if m else (0, 0))
        grid.append(row)
    ax.imshow([[d / n if n else 0 for d, n in r] for r in grid], cmap=blues, vmin=0, vmax=1, aspect="auto")
    for i, r in enumerate(grid):
        for j, (d, n) in enumerate(r):
            ax.text(j, i, f"{d}/{n}" if n else "–", ha="center", va="center",
                    color="#ffffff" if n and d / n > 0.55 else TEXT)
    ax.set_xticks(range(len(sets)), [s.replace(" ", "\n", 1) for s in sets], rotation=0)
    ax.set_yticks(range(len(classes)), classes)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_title("Events detected / events (correct-type alert within the event window + grace)", fontsize=9,
                 color=TEXT2, loc="left")
    fig.tight_layout()
    fig.savefig(OUT / "detection_matrix.png", dpi=160)
    plt.close(fig)

    # latency per event
    cls = [c for c in CLASSES if c != "normal"]
    fig, ax = plt.subplots(figsize=(8.4, 4.0))
    off = {n: (i - 1.5) * 0.17 for i, n in enumerate(DEFENSES)}
    for n in DEFENSES:
        xs, ys = [], []
        for e in events:
            if e["defense"] == n and e["latency_sim_s"] is not None and e["class"] in cls:
                xs.append(max(e["latency_sim_s"], 10) / 60)
                ys.append(cls.index(e["class"]) + off[n])
        ax.scatter(xs, ys, s=36, color=COLORS[n], edgecolors="#ffffff", linewidths=1.5, label=n, zorder=3)
    ax.set_xscale("log")
    ax.set_yticks(range(len(cls)), cls)
    ax.invert_yaxis()
    ax.set_xlabel("detection latency [sim-min], log scale (latencies < 10 sim-s drawn at 10 s)")
    ax.grid(axis="x", color="#ececec", linewidth=0.8, zorder=0)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(1.01, 1.0))
    ax.set_title("Detection latency per event (held-out evaluation experiments, SIMULATED time)", fontsize=9,
                 color=TEXT2, loc="left")
    fig.tight_layout()
    fig.savefig(OUT / "latency.png", dpi=160)
    plt.close(fig)


# ------------------------------------------------------------------------------------------------ 5. main

def fmt(v: Any) -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".") if abs(v) < 100 else f"{v:.0f}"
    return str(v)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--split", required=True, choices=["eval"], help="only the held-out evaluation split")
    ap.add_argument("--host", default="coldpi")
    ap.add_argument("--refresh", action="store_true", help="replay on the Pi again even if cached alerts exist")
    ap.add_argument("--offline", action="store_true", help="use the cached alerts only (no ssh)")
    a = ap.parse_args(argv)
    host = None if a.offline else a.host
    frozen = check_frozen(host)
    OUT.mkdir(parents=True, exist_ok=True)
    exps = experiments()
    scored, replays, ops = [], {}, []
    for e in exps:
        if not host and not (OUT / "alerts" / f"{e['id']}.jsonl").exists():
            raise SystemExit(f"no cached alerts for {e['id']}; run without --offline")
        since = iso(t(e["started"]) + e["offset"] - 1)
        until = iso(t(e["finished"]) + e["offset"] + 1)
        alerts, info = replay(host or "", e["id"], f"--db ~/coldchain/data/coldchain.db --since {since} --until {until}",
                              a.refresh)
        info["window_pi_clock"] = [since, until]
        replays[e["id"]] = info
        sc = score_experiment(e, alerts, SimClock(e))
        scored.append((e, sc))
        ov = operator_view(e)
        if ov:
            ops.append(ov)
        print(f"{e['id']:34s} {e['class']:26s} events={len(e['events'])} "
              + " ".join(f"{n.split()[0]}:{sum(r['detected'] for r in sc['events'][n])}/fp{sc['fp'][n]}"
                         for n in DEFENSES))

    metrics: list[dict[str, Any]] = []
    for c in CLASSES:
        rows = [(e, s) for e, s in scored if e["class"] == c]
        if rows:
            metrics += aggregate(rows, c)
    metrics += aggregate(scored, "overall")
    disc = disconnect_case(host or "", a.refresh) if host or (OUT / "alerts" / "disconnect-test-2026-12-01.jsonl").exists() else None
    if disc:
        metrics += aggregate([(disc["exp"], disc["scored"])], "reference disconnected (dev)")
    overlay = spoof_overlay(host or "", a.refresh) if host or (OUT / "alerts" / "spoof_overlay_coupled-001.json").exists() else None

    events_rows = []
    for e, sc in scored + ([(disc["exp"], disc["scored"])] if disc else []):
        for n in SETS:
            for ev, r in zip(e["events"], sc["events"][n]):
                events_rows.append({"experiment": e["id"], "class": ev["class"], "event": ev["type"],
                                    "start_sim_s": ev["start"], "end_sim_s": ev["end"], "defense": n, **r})
    with (OUT / "metrics.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(metrics[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(metrics)
    with (OUT / "events.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(events_rows[0]), lineterminator="\n")
        w.writeheader()
        for r in events_rows:
            w.writerow({k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in r.items()})
    plots(metrics, events_rows)
    res = live_resources()
    summary = {"generated_utc": iso(datetime.now(timezone.utc).timestamp()), "split": "evaluation",
               "data_origin": "simulated (refrigerator); physical DHT11 only in the reference-sensor cases",
               "frozen": frozen, "grace_sim_s": GRACE_SIM_S, "window_sim_s": WINDOW_SIM_S,
               "experiments": [{"id": e["id"], "class": e["class"], "events": e["events"], "sim_h": e["duration"] / 3600,
                                "fp": sc["fp"], "fp_examples": sc["fp_examples"], "other_in_window": sc["other_in_window"],
                                "windows": sc["windows"], "replay": replays[e["id"]]} for e, sc in scored],
               "operator_view_no_defense": ops, "disconnect_test": {k: v for k, v in (disc or {}).items() if k != "exp"},
               "spoof_overlay": overlay, "live_resources": res}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8", newline="\n")
    write_markdown(summary, metrics, events_rows, scored)
    print(f"wrote {OUT}")
    return 0


def write_markdown(s: dict[str, Any], metrics: list[dict[str, Any]], events_rows: list[dict[str, Any]],
                   scored: list[tuple[dict[str, Any], dict[str, Any]]]) -> None:
    L: list[str] = []
    a = L.append
    fr = s["frozen"]
    a("# Task 3.7: evaluation on the held-out experiments")
    a("")
    a(f"Generated {s['generated_utc']} by `python -m pc.analysis.evaluate --split eval`. Definitions: "
      "[`docs/evaluation.md`](../../../docs/evaluation.md). Refrigerator data **SIMULATED**; DHT11 data **PHYSICAL**.")
    a(f"Detection config frozen at tag `{fr['tag']}` (commit `{fr['commit'][:7]}`), detection.yaml sha256 "
      f"`{fr['sha256'][FROZEN_FILES[0]][:16]}…` (Pi: `{(fr['pi_detection_yaml_sha256'] or 'not checked')[:16]}…`).")
    a(f"Grace {GRACE_SIM_S:g} sim-s, window {WINDOW_SIM_S:g} sim-s. Latencies are SIMULATED seconds (speedup 1000).")
    a("")

    def table(level: str, classes: list[str], cols: list[tuple[str, str]], sets: list[str]) -> None:
        a("| Class | System | " + " | ".join(c for _, c in cols) + " |")
        a("|---|---|" + "---|" * len(cols))
        for c in classes:
            for n in sets:
                m = next((x for x in metrics if x["level"] == level and x["class"] == c and x["defense"] == n), None)
                if m:
                    a(f"| {c} | {n} | " + " | ".join(fmt(m[k]) for k, _ in cols) + " |")

    ev_cols = [("events", "events"), ("detected", "detected"), ("recall", "recall"),
               ("recall_during_event", "recall during attack"), ("tp_alerts", "TP alerts"),
               ("fp_alerts", "FP alerts"), ("precision", "precision"), ("f1", "F1"),
               ("fp_per_24_sim_h", "FP / 24 sim-h"), ("latency_median_sim_s", "latency median [sim-s]"),
               ("latency_p95_sim_s", "latency p95 [sim-s]")]
    w_cols = [("tp", "TP"), ("fp", "FP"), ("fn", "FN"), ("tn", "TN"), ("recall", "recall"),
              ("precision", "precision"), ("f1", "F1"), ("fpr", "FPR")]
    a("## 1. Combined system, per attack class (event level)")
    a("")
    table("event", CLASSES + ["overall", "reference disconnected (dev)"], ev_cols, ["combined"])
    a("")
    a("## 2. Each defense alone vs combined vs no defense (event level)")
    a("")
    table("event", [c for c in CLASSES if c != "normal"] + ["overall"], ev_cols[:8] + ev_cols[9:], SETS)
    a("")
    a("## 3. Window level (10 sim-min windows)")
    a("")
    table("window", CLASSES + ["overall"], w_cols, SETS)
    a("")
    a("![window confusion matrices](confusion_window.png)")
    a("![detection matrix](detection_matrix.png)")
    a("![latency](latency.png)")
    a("")
    a("## 4. Per event (combined system)")
    a("")
    a("| Experiment | Event | Window [sim-h] | Detected | During attack | First correct alert | Latency [sim-min] | Defenses | D1 | D2 | D3 |")
    a("|---|---|---|---|---|---|---|---|---|---|---|")
    by = defaultdict(dict)
    for r in events_rows:
        by[(r["experiment"], r["event"], r["start_sim_s"])][r["defense"]] = r
    for (ex, ev, st), d in by.items():
        c = d["combined"]
        lat = c["latency_sim_s"]
        dd = lambda n: "yes" if d[n]["detected"] else "no"  # noqa: E731
        a(f"| {ex} | {ev} | {st / 3600:.2f}–{d['combined']['end_sim_s'] / 3600:.2f} | **{'yes' if c['detected'] else 'NO'}** | "
          f"{'yes' if c.get('detected_during_event') else ('**no** (only after it ended)' if c['detected'] else '–')} | "
          f"{c['first_alert'] or '–'}{' (wall-mapped)' if c['first_alert_mapped_from_wall'] else ''} | "
          f"{fmt(lat / 60) if lat is not None else '–'} | {', '.join(c['detectors']) or '–'} | "
          f"{dd('D1 sensor integrity')} | {dd('D2 compressor / state')} | {dd('D3 energy')} |")
    a("")
    a("## 5. No defense: what the operator would have seen (reported) vs what happened (ground truth)")
    a("")
    a("No alert at all (recall 0 for every class). Values inside the attack / fault window:")
    a("")
    a("| Experiment | True temp [°C] | Reported temp [°C] (device stream) | Injected temp [°C] | True min > 8 °C | Reported min > 8 °C | median / max \\|reported − true\\| [K] | State misreported | Power true / reported [W] | Energy true / reported [Wh] |")
    a("|---|---|---|---|---|---|---|---|---|---|")
    for o in s["operator_view_no_defense"]:
        ij = o.get("injected_temp_c")
        ijs = f"{ij[0]}–{ij[1]} ({o['injected_messages']} msgs)" if ij else "–"
        rp = o["reported_temp_c"]
        a(f"| {o['experiment']} | {o['true_temp_c'][0]}–{o['true_temp_c'][1]} | "
          f"{f'{rp[0]}–{rp[1]}' if rp else '–'} | {ijs} | {o['true_min_above_8c']} | {fmt(o['reported_min_above_8c'])} | "
          f"{fmt(o['abs_reported_minus_true_c_median'])} / {fmt(o['abs_reported_minus_true_c_max'])} | "
          f"{fmt(o['state_misreported_share'])} | {fmt(o['power_true_mean_w'])} / {fmt(o['power_reported_mean_w'])} | "
          f"{fmt(o['energy_true_wh'])} / {fmt(o['energy_reported_wh'])} |")
    a("")
    a("## 6. Spoofing split by offset size and by source of the detection")
    a("")
    a("Held-out spoofing experiments (standalone simulation: there is **no physical reference** in these runs, so "
      "`reference_check` cannot compare them; every detection here comes from the other detectors):")
    a("")
    a("| Experiment | Variant | median / max \\|reported − true\\| [K] | share of attack time > 2.5 K | vs DHT11 tolerance 2.5 °C | Detected | During attack | By |")
    a("|---|---|---|---|---|---|---|---|")
    opv = {o["experiment"]: o for o in s["operator_view_no_defense"]}
    for e, sc in scored:
        if e["class"] != "spoofing":
            continue
        o = opv.get(e["id"], {})
        mx = o.get("abs_reported_minus_true_c_median")
        c = sc["events"]["combined"][0]
        sh, mxx = o.get("share_above_2_5c"), o.get("abs_reported_minus_true_c_max")
        size = "–" if sh is None else ("below" if (mxx or 0) <= 2.5 else ("above" if sh >= 0.5 else "crosses it"))
        a(f"| {e['id']} | {e['variant']} | {fmt(mx)} / {fmt(mxx)} | {fmt(sh)} | {size} | "
          f"{'yes' if c['detected'] else 'NO'} | {'yes' if c.get('detected_during_event') else 'no'} | {', '.join(f'{k} ×{v}' for k, v in c['types'].items()) or '–'} |")
    ov = s.get("spoof_overlay")
    if ov:
        a("")
        a("Reference comparison (`reference_check` alone) on the PHYSICAL reference-coupled recording `coupled-001`, "
          "offset overlaid for 60 min (Task 3.3 method; **development data, not held-out**, owner decision):")
        a("")
        a("| Offset [K] | vs tolerance 2.5 °C | Alerts inside | Outside (FP) | Latency [s] | max \\|smoothed diff\\| [°C] |")
        a("|---|---|---|---|---|---|")
        for k, r in ov["results"].items():
            v = abs(float(k))
            a(f"| {k} | {'above' if v > 2.5 else ('at' if v == 2.5 else 'below')} | {r['disagreement_inside']} | "
              f"{r['disagreement_outside']} | {fmt(r['latency_s'])} | {fmt(r['max_abs_smoothed_diff_c'])} |")
    d = s.get("disconnect_test")
    if d:
        a("")
        a("## 7. Reference sensor disconnected (Task 3.3 live test, PHYSICAL, development data)")
        a("")
        a("Replayed from the detect input log (with ticks) through the frozen config. Events:")
        a("")
        for ev, r in zip(d["events"], d["scored"]["events"]["combined"]):
            a(f"* {ev['type']}: {ev['start']:.0f}–{ev['end']:.0f} s → "
              f"{'detected' if r['detected'] else 'NOT detected'}, latency {fmt(r['latency_sim_s'])} s ({r['first_alert']})")
        a(f"* integrity / spoofing alerts during the test: **{d['integrity_alerts_during_test']}**; "
          f"false positives: {d['scored']['fp']['combined']}")
        a("* all alerts: " + "; ".join(d["alerts"]))
    a("")
    a("## 8. False positives and alerts in windows of another type (combined)")
    a("")
    a("| Experiment | Class | sim-h | FP alerts | Examples | In-window alerts of another type |")
    a("|---|---|---|---|---|---|")
    for x in s["experiments"]:
        a(f"| {x['id']} | {x['class']} | {x['sim_h']:g} | {x['fp']['combined']} | "
          f"{'<br>'.join(x['fp_examples']['combined']) or '–'} | "
          f"{', '.join(f'{k} ×{v}' for k, v in x['other_in_window']['combined'].items()) or '–'} |")
    a("")
    a("## 9. Pi CPU / RAM")
    a("")
    a("Offline replay of each experiment on the Pi 5 (one process, frozen config; CPU = user + sys):")
    a("")
    a("| Experiment | messages | CPU [s] | wall [s] | msg / CPU-s | peak RSS [MB] | CPU-s per sim-h |")
    a("|---|---|---|---|---|---|---|")
    tot_cpu = tot_msg = tot_h = 0.0
    for x in s["experiments"]:
        r = x["replay"]
        cpu = r["user_s"] + r["sys_s"]
        tot_cpu, tot_msg, tot_h = tot_cpu + cpu, tot_msg + r["messages"], tot_h + x["sim_h"]
        a(f"| {x['id']} | {r['messages']} | {cpu:.2f} | {r['wall_s']:.2f} | {r['messages'] / cpu:.0f} | "
          f"{r['max_rss_mb']:.1f} | {cpu / x['sim_h']:.3f} |")
    a(f"| **total** | {tot_msg:.0f} | {tot_cpu:.1f} | | {tot_msg / tot_cpu:.0f} | | {tot_cpu / tot_h:.3f} |")
    lr = s.get("live_resources")
    if lr:
        a("")
        a(f"Live service (Task 3.6, {lr['source']}), CPU % of one core:")
        a("")
        a("| Rate [msg/s] | detect CPU mean / max | detect RSS max [MB] | ingest CPU mean | mosquitto CPU mean | dropped | alert processing max [s] |")
        a("|---|---|---|---|---|---|---|")
        for r in lr["load_test"]:
            a(f"| {r['rate_msg_s']:g} | {r['detect_cpu_pct_mean']} / {r['detect_cpu_pct_max']} % | {r['detect_rss_mb_max']} | "
              f"{r['ingest_cpu_pct_mean']} % | {r['mosquitto_cpu_pct_mean']} % | {r['dropped_detect']} | "
              f"{r['probe_processing_latency_max_s']} |")
    a("")
    a("## 10. DL detector (comparison d)")
    a("")
    a("Not evaluated: the optional deep-learning detector (Task 3.7b) has not been built.")
    a("")
    a("## 11. Failure cases (generated; the reasons are in docs/evaluation.md)")
    a("")
    a("Combined system, missed or detected only after the attack had ended:")
    a("")
    n_fail = 0
    for e, sc in scored:
        for ev, r in zip(e["events"], sc["events"]["combined"]):
            if not r["detected"] or not r.get("detected_during_event"):
                n_fail += 1
                a(f"* **{e['id']}** ({ev['type']}, sim {ev['start'] / 3600:.2f}–{ev['end'] / 3600:.2f} h): "
                  + ("not detected by any defense" if not r["detected"] else
                     f"first alert {r['first_alert']} only {fmt((ev['start'] + r['latency_sim_s'] - ev['end']) / 60)} sim-min "
                     "after the attack ended (the spoofed stream jumps back)"))
    if not n_fail:
        a("* none")
    a("")
    a("Each defense alone, events it misses (in brackets: who catches them):")
    a("")
    a("| Defense | Missed events |")
    a("|---|---|")
    for n in DEFENSES:
        if n == "combined":
            continue
        miss = []
        for e, sc in scored:
            for ev, r, rc in zip(e["events"], sc["events"][n], sc["events"]["combined"]):
                if not r["detected"]:
                    miss.append(f"{e['id']} ({'/'.join(rc['detectors']) or 'nobody'})")
        a(f"| {n} | {len(miss)} of {sum(len(e['events']) for e, _ in scored)}: {', '.join(miss) or '–'} |")
    a("")
    (OUT / "results.md").write_text("\n".join(L) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(main())
