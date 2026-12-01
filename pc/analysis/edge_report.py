"""Task 3.6 edge report: detection latency, transport latency, drops, ESP8266, resources, load test, isolation.

    .\\.venv\\Scripts\\python.exe -m pc.analysis.edge_report --session experiments/results/edge/session.json

session.json (written by hand / the operator while running the session):
    {"session_start_utc": ..., "session_end_utc": ...,
     "runs": ["datasets/edge/live-ref-edge-spoof-001", ...],      live runs, normal service
     "fault_isolation": {"run": "datasets/edge/edge-fi-001", "flag": "energy_monitor:300"},
     "load_test": "experiments/results/edge/load_test_sent.csv",
     "clock": ["experiments/results/edge/clock_before.json", ...]}
The Pi side comes from `raspberry_pi.tools.edge_query` over ssh (read-only); the resource CSV from
`raspberry_pi.tools.measure_resources` must already be copied to experiments/results/edge/resources.csv.

Clocks: Pi receive times are Pi clock (chrony/NTP), payload timestamps are PC clock. Transport latency is
reported raw and corrected by the measured offset (offset = Pi - PC): latency = (receive - publish) - offset.
Detection latency = alert emitted_time - Pi receive time of the first attack/fault message: both Pi clock.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from raspberry_pi.alerts.correlate import correlate, is_evidence

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "experiments" / "results" / "edge"
PI_PY = "cd ~/coldchain/app && ~/coldchain/venv/bin/python -m raspberry_pi.tools.edge_query"
NOT_DETECTION = {"reference_unavailable", "reference_available", "reference_time_unsynced"}


def t(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def shift(s: str, sec: float) -> str:
    return iso(t(s) + sec)


def pi_query(since: str, until: str, run_ids: list[str] | None = None, messages: bool = True) -> dict[str, Any]:
    cmd = f"{PI_PY} --since {since} --until {until}"
    if run_ids:
        cmd += " --run-ids " + " ".join(run_ids)
    if not messages:
        cmd += " --no-messages"
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "coldpi", cmd], capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-2000:])
    return json.loads(r.stdout)


def q(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    return round(s[min(len(s) - 1, max(0, int(round(p / 100 * (len(s) - 1)))))], 4)


def stats(vals: list[float]) -> dict[str, Any]:
    return {"n": len(vals), "median": q(vals, 50), "p95": q(vals, 95), "p99": q(vals, 99),
            "max": round(max(vals), 4) if vals else None, "min": round(min(vals), 4) if vals else None,
            "mean": round(statistics.fmean(vals), 4) if vals else None}


class Offset:
    """Pi - PC clock offset, linear between the measurements (the PC clock drifts; Windows time service off)."""

    def __init__(self, clocks: list[dict[str, Any]]) -> None:
        self.pts = sorted((t(c["measured_utc_pc"]), c["offset_pi_minus_pc_s"]) for c in clocks) or [(0.0, 0.0)]

    def __call__(self, ts: float) -> float:
        p = self.pts
        if len(p) == 1 or ts <= p[0][0]:
            return p[0][1]
        for (t0, o0), (t1, o1) in zip(p, p[1:]):
            if ts <= t1:
                return o0 + (o1 - o0) * (ts - t0) / (t1 - t0)
        return p[-1][1]


def detection_alerts(alerts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [a for a in alerts if is_evidence(a) and a["type"] not in NOT_DETECTION]


# ---------------------------------------------------------------------------------------------- live runs

def load_run(run_dir: Path) -> dict[str, Any]:
    meta = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    labels = list(csv.DictReader((run_dir / "labels.csv").open(encoding="utf-8")))
    sent = [json.loads(line) for line in (run_dir / "sent_messages.jsonl").open(encoding="utf-8")]
    return {"meta": meta, "labels": labels, "sent": sent, "dir": run_dir}


def analyse_run(run: dict[str, Any], offset: Offset, pi: dict[str, Any]) -> dict[str, Any]:
    meta, sent = run["meta"], run["sent"]
    rid = meta["run_id"]
    rx: dict[tuple[str, str, int, str], list[str]] = defaultdict(list)
    for mt, _topic, r, seq, ts, recv, _sim in pi["messages"]:
        rx[(mt, r, seq, ts)].append(recv)

    def receive(rec: dict[str, Any]) -> str | None:
        p = rec["payload"]
        hits = rx.get((rec["topic_name"], p["run_id"], p["sequence"], p["timestamp"]))
        return min(hits) if hits else None

    # transport latency + drops (messages with a fresh publish timestamp: simulator and substitute attacker)
    lat_raw, lat_cor, missing, per_topic_sent = [], [], 0, Counter()
    for rec in sent:
        if not rec.get("published") or rec["source"] == "attacker_inject":
            continue
        per_topic_sent[rec["topic_name"]] += 1
        r = receive(rec)
        if r is None:
            missing += 1
            continue
        pub = t(rec["payload"]["timestamp"])
        lat_raw.append(t(r) - pub)
        lat_cor.append(t(r) - pub - offset(pub))
    inject = [r for r in sent if r["source"] == "attacker_inject" and r.get("published")]
    inject_missing = sum(receive(r) is None for r in inject)
    received_db = Counter(m[0] for m in pi["messages"] if m[2] == rid)

    # events: the attack window (if any) and each scenario fault / ground-truth override
    events = []
    for lab in run["labels"]:
        if lab["label"] == "attack" and lab["attack_type"] == "null_attack":
            continue
        if lab["label"] == "ground_truth_override":   # the physical side of the attack itself, not another event
            continue
        if not lab["first_attacked_step"]:
            continue
        k = int(lab["first_attacked_step"])
        if lab["label"] == "attack" and lab["mode"] == "inject":
            first = [r for r in inject if r["step"] >= k]
        else:
            first = [r for r in sent if r["step"] == k and r["source"] != "attacker_inject"]
        recvs = [x for x in (receive(r) for r in first[:50]) if x]
        events.append({"label": lab["label"], "event": lab["attack_type"], "start_sim_s": float(lab["start_sim_s"]),
                       "end_sim_s": float(lab["end_sim_s"]), "first_msg_receive": min(recvs) if recvs else None,
                       "event_wall_start": lab["start_wall_utc"], "event_wall_end": lab["end_wall_utc"]})

    det = detection_alerts(pi["alerts"])
    rows = []
    for i, ev in enumerate(events):
        if ev["first_msg_receive"] is None:
            rows.append({**ev, "detected": False, "note": "first event message not found on the Pi"})
            continue
        t0 = t(ev["first_msg_receive"])
        nxt = [e for e in events[i + 1:] if e["first_msg_receive"]]
        horizon = t(nxt[0]["first_msg_receive"]) if nxt else t(meta["finished_utc"]) + 60
        # alerts of this run attributed by sim time; alerts of other run_ids (e.g. replayed run_id) by wall time
        # other run_ids (e.g. the replayed run's) only while the event's messages are being sent (+30 s)
        other_until = min(horizon, t(ev["event_wall_end"]) + 30)
        cand = [a for a in det if t(a["timestamp"]) >= t0 - 0.001 and t(a["timestamp"]) < horizon
                and ((a.get("run_id") == rid and (a.get("sim_time_s") is None or a["sim_time_s"] >= ev["start_sim_s"]))
                     or (a.get("run_id") != rid and t(a["timestamp"]) <= other_until))]
        cand.sort(key=lambda a: a.get("emitted_time") or a["timestamp"])
        if not cand:
            rows.append({**ev, "detected": False})
            continue
        a = cand[0]
        rows.append({**ev, "detected": True, "first_alert_type": a["type"], "first_alert_detector": a["detector"],
                     "first_alert_severity": a["severity"], "first_alert_emitted": a.get("emitted_time"),
                     "detection_latency_wall_s": round(t(a.get("emitted_time") or a["timestamp"]) - t0, 3),
                     "processing_latency_s": round(t(a.get("emitted_time") or a["timestamp"]) - t(a["timestamp"]), 4),
                     "detection_latency_sim_s": (round(a["sim_time_s"] - ev["start_sim_s"], 1)
                                                 if a.get("run_id") == rid and a.get("sim_time_s") is not None
                                                 else None),
                     "first_alert_during_event": (a.get("run_id") != rid or a.get("sim_time_s") is None
                                                  or a["sim_time_s"] <= ev["end_sim_s"]),
                     "alerts_in_event": len(cand), "detectors_in_event": sorted({c["detector"] for c in cand}),
                     "types_in_event": dict(Counter(c["type"] for c in cand))})
    first_ev = min((t(e["first_msg_receive"]) for e in events if e["first_msg_receive"]), default=None)
    before = [a for a in det if a.get("run_id") == rid and (first_ev is None or t(a["timestamp"]) < first_ev)]
    return {
        "run_id": rid, "experiment_id": meta["experiment_id"], "mode": meta.get("mode", "standalone"),
        "speedup": meta["simulation"]["speedup"], "duration_sim_s": meta["simulation"]["duration_sim_s"],
        "started_utc": meta["started_utc"], "finished_utc": meta["finished_utc"],
        "wall_s": round(t(meta["finished_utc"]) - t(meta["started_utc"]), 1),
        "sent": dict(per_topic_sent), "sent_inject": len(inject), "received_db": dict(received_db),
        "missing_on_pi": missing, "inject_missing_on_pi": inject_missing,
        "detect_input": pi["detect_input"].get(rid, 0),
        "transport_latency_raw_s": stats(lat_raw),
        "transport_latency_corrected_s": stats(lat_cor),
        "events": rows,
        "alerts_total": len(pi["alerts"]), "alert_types": dict(Counter(a["type"] for a in pi["alerts"])),
        "detection_alerts_before_first_event": len(before),
        "detection_alerts_before_first_event_types": dict(Counter(a["type"] for a in before)),
    }


# ---------------------------------------------------------------------------------------------- resources

def load_resources(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(path.open(encoding="utf-8"))) if path.exists() else []


def resources_in(res: list[dict[str, str]], since: str, until: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    rows = [r for r in res if since <= r["utc"] <= until]
    for unit in ("mosquitto", "coldchain-ingest", "coldchain-detect"):
        u = [r for r in rows if r["unit"] == unit]
        cpu = [float(r["cpu_pct"]) for r in u if r["cpu_pct"]]
        rss = [float(r["rss_mb"]) for r in u if r["rss_mb"]]
        out[unit] = {"cpu_pct_mean": round(statistics.fmean(cpu), 2) if cpu else None,
                     "cpu_pct_p95": q(cpu, 95), "cpu_pct_max": max(cpu) if cpu else None,
                     "rss_mb_max": max(rss) if rss else None, "rss_mb_last": rss[-1] if rss else None,
                     "pids": sorted({r["pid"] for r in u})}
    s = [r for r in rows if r["unit"] == "system"]
    sc = [float(r["sys_cpu_pct"]) for r in s if r["sys_cpu_pct"]]
    temp = [float(r["soc_temp_c"]) for r in s if r["soc_temp_c"]]
    out["system"] = {"samples": len(s), "cpu_pct_mean": round(statistics.fmean(sc), 2) if sc else None,
                     "cpu_pct_max": max(sc) if sc else None,
                     "mem_used_mb_max": max((float(r["sys_mem_used_mb"]) for r in s), default=None),
                     "soc_temp_c_max": max(temp) if temp else None, "soc_temp_c_mean": round(statistics.fmean(temp), 1) if temp else None,
                     "throttled": sorted({r["throttled"] for r in s})}
    return out


# ---------------------------------------------------------------------------------------------- ESP8266

def esp_summary(pi: dict[str, Any], since: str, until: str) -> tuple[dict[str, Any], list[list[Any]]]:
    ref = pi["reference"]
    span_min = (t(until) - t(since)) / 60
    gaps, lost, boots, prev = [], 0, Counter(), None
    status = Counter()
    lat = []
    for recv, seq, boot, ts, _temp, st in ref:
        boots[boot] += 1
        status[st] += 1
        if ts:
            lat.append(t(recv) - t(ts))
        if prev and prev[1] == boot:
            if seq > prev[0] + 1:
                lost += seq - prev[0] - 1
            gaps.append(t(recv) - t(prev[2]))
        prev = (seq, boot, recv)
    conn = pi.get("esp_connections", [])
    per_min: Counter[str] = Counter(r[0][:16] for r in ref)
    minutes = []
    m = t(since) // 60 * 60
    while m < t(until):
        k = iso(m)[:16]
        minutes.append([k + ":00Z", per_min.get(k, 0)])
        m += 60
    return {"messages": len(ref), "rate_msg_per_min": round(len(ref) / span_min, 2) if span_min else None,
            "expected_per_min": 6.0, "lost_by_sequence": lost, "boot_ids": dict(boots), "sensor_status": dict(status),
            "interval_s": stats(gaps), "receive_minus_esp_timestamp_s": stats(lat),
            "broker_connects": sum("New client connected" in c for c in conn),
            "broker_timeouts": sum("exceeded timeout" in c for c in conn),
            "broker_lines": conn[-20:]}, minutes


# ---------------------------------------------------------------------------------------------- load test

def analyse_load(path: Path, offset: Offset, res: list[dict[str, str]]) -> list[dict[str, Any]]:
    out = []
    for step in csv.DictReader(path.open(encoding="utf-8")):
        rid = step["run_id"]
        probes = step["probe_run_ids"].split()
        until = shift(step["end_utc"], 60)
        pi = pi_query(shift(step["start_utc"], -2), until, [rid, *probes])
        msgs = [m for m in pi["messages"] if m[2] == rid]
        lat = [t(m[5]) - t(m[4]) - offset(t(m[4])) for m in msgs]
        recv_probe = {m[2]: m[5] for m in pi["messages"] if m[2] in probes}
        sent_probe = {m[2]: m[4] for m in pi["messages"] if m[2] in probes}
        beats = {a["run_id"]: a for a in pi["alerts"] if a["type"] == "heartbeat" and a.get("run_id") in probes}
        proc = [t(beats[p]["emitted_time"]) - t(recv_probe[p]) for p in beats if p in recv_probe]
        e2e = [t(beats[p]["emitted_time"]) - t(sent_probe[p]) - offset(t(sent_probe[p])) for p in beats
               if p in sent_probe]
        sent = int(step["sent"])
        r = resources_in(res, step["start_utc"], step["end_utc"])
        qmax = [s.get("queue") for s in pi["detect_stats"] if s.get("queue") is not None]
        out.append({
            "rate_msg_s": float(step["rate_msg_s"]), "achieved_rate_msg_s": float(step["achieved_rate_msg_s"]),
            "duration_s": float(step["duration_s"]), "sent": sent, "received_db": len(msgs),
            "detect_processed": pi["detect_input"].get(rid, 0), "dropped_db": sent - len(msgs),
            "dropped_detect": sent - pi["detect_input"].get(rid, 0),
            "probes_sent": len(probes), "probes_alerted": len(beats),
            "transport_latency_median_s": q(lat, 50), "transport_latency_p95_s": q(lat, 95),
            "transport_latency_p99_s": q(lat, 99), "transport_latency_max_s": round(max(lat), 4) if lat else None,
            "probe_processing_latency_median_s": q(proc, 50), "probe_processing_latency_max_s": q(proc, 100),
            "probe_end_to_end_latency_median_s": q(e2e, 50), "probe_end_to_end_latency_max_s": q(e2e, 100),
            "detect_queue_max_logged": max(qmax) if qmax else None,
            "detect_cpu_pct_mean": r["coldchain-detect"]["cpu_pct_mean"],
            "detect_cpu_pct_max": r["coldchain-detect"]["cpu_pct_max"],
            "ingest_cpu_pct_mean": r["coldchain-ingest"]["cpu_pct_mean"],
            "mosquitto_cpu_pct_mean": r["mosquitto"]["cpu_pct_mean"],
            "detect_rss_mb_max": r["coldchain-detect"]["rss_mb_max"],
            "ingest_rss_mb_max": r["coldchain-ingest"]["rss_mb_max"],
            "system_cpu_pct_mean": r["system"]["cpu_pct_mean"], "soc_temp_c_max": r["system"]["soc_temp_c_max"],
        })
    return out


# ---------------------------------------------------------------------------------------------- isolation

def analyse_isolation(fi: dict[str, Any], offset: Offset) -> dict[str, Any]:
    run = load_run(REPO / fi["run"])
    meta = run["meta"]
    pi = pi_query(shift(meta["started_utc"], -120), shift(meta["finished_utc"], 60), [meta["run_id"]])
    a = analyse_run(run, offset, pi)
    health = [x for x in pi["alerts"] if x["type"] == "detector_health"]
    target = fi["flag"].split(":")[0]
    disabled_at = next((x["timestamp"] for x in health if x["evidence"].get("disabled")), None)
    after = [x for x in pi["alerts"] if disabled_at and x["timestamp"] > disabled_at and x["detector"] != "engine"]
    return {"flag": fi["flag"], "target_detector": target, "run": a,
            "detector_health": [{"timestamp": x["timestamp"], "severity": x["severity"], "reason": x["reason"],
                                 "detector": x["evidence"].get("detector"), "error_type": x["evidence"].get("error_type"),
                                 "disabled": x["evidence"].get("disabled")} for x in health],
            "disabled_at": disabled_at,
            "alerts_after_disable_by_detector": dict(Counter(x["detector"] for x in after)),
            "target_alerts_after_disable": sum(x["detector"] == target for x in after),
            "ingestion_complete": a["missing_on_pi"] == 0,
            "detect_processed_equals_sent": a["detect_input"] == sum(a["sent"].values())}


# ---------------------------------------------------------------------------------------------- main

def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str] | None = None) -> None:
    fields = fields or list(rows[0]) if rows else []
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in r.items()})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--session", default=str(OUT / "session.json"))
    a = ap.parse_args(argv)
    ses = json.loads(Path(a.session).read_text(encoding="utf-8"))
    clocks = [json.loads((REPO / c).read_text(encoding="utf-8")) for c in ses.get("clock", [])]
    offset = Offset(clocks)
    res = load_resources(OUT / "resources.csv")

    runs, all_alerts = [], []
    for rd in ses["runs"]:
        run = load_run(REPO / rd)
        m = run["meta"]
        pi = pi_query(shift(m["started_utc"], -5), shift(m["finished_utc"], 60))
        r = analyse_run(run, offset, pi)
        r["resources"] = resources_in(res, m["started_utc"], m["finished_utc"])
        runs.append(r)
        all_alerts += pi["alerts"]
        print(f"{r['run_id']}: {[(e['event'], e.get('detected'), e.get('detection_latency_wall_s')) for e in r['events']]}")

    whole = pi_query(ses["session_start_utc"], ses["session_end_utc"], messages=False)
    esp, per_min = esp_summary(whole, ses["session_start_utc"], ses["session_end_utc"])
    uniq = {x["alert_id"]: x for x in all_alerts + whole["alerts"]}
    alerts = sorted(uniq.values(), key=lambda x: (x["timestamp"], x["alert_id"]))
    incidents = correlate(alerts, gap_s=120)
    load = analyse_load(REPO / ses["load_test"], offset, res) if ses.get("load_test") else []
    iso_ = analyse_isolation(ses["fault_isolation"], offset) if ses.get("fault_isolation") else None
    session_res = resources_in(res, ses["session_start_utc"], ses["session_end_utc"])

    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "alerts_raw.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for x in alerts:
            fh.write(json.dumps(x, separators=(",", ":")) + "\n")
    (OUT / "incidents.json").write_text(json.dumps(incidents, indent=1), encoding="utf-8", newline="\n")
    det_rows = [{"run_id": r["run_id"], "speedup": r["speedup"], **e} for r in runs for e in r["events"]]
    write_csv(OUT / "detection_latency.csv", det_rows,
              ["run_id", "speedup", "label", "event", "start_sim_s", "end_sim_s", "first_msg_receive", "detected",
               "first_alert_type", "first_alert_detector", "first_alert_severity", "first_alert_emitted",
               "first_alert_during_event",
               "detection_latency_wall_s", "detection_latency_sim_s", "processing_latency_s", "alerts_in_event",
               "detectors_in_event"])
    write_csv(OUT / "transport_latency.csv",
              [{"run_id": r["run_id"], "speedup": r["speedup"],
                "clock_offset_pi_minus_pc_s": round(offset(t(r["started_utc"])), 4),
                **{f"raw_{k}": v for k, v in r["transport_latency_raw_s"].items()},
                **{f"corrected_{k}": v for k, v in r["transport_latency_corrected_s"].items()},
                "sent": sum(r["sent"].values()), "missing_on_pi": r["missing_on_pi"],
                "detect_processed": r["detect_input"]} for r in runs])
    if load:
        write_csv(OUT / "load_test.csv", load)
    with (OUT / "esp8266_per_minute.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["minute_utc", "reference_messages"])
        w.writerows(per_min)
    summary = {"generated_utc": iso(datetime.now(timezone.utc).timestamp()), "session": ses,
               "clock": {"measurements": clocks, "offset_model": "linear interpolation between measurements",
                         "drift_ms_per_min": round(1000 * 60 * (offset.pts[-1][1] - offset.pts[0][1])
                                                   / max(1.0, offset.pts[-1][0] - offset.pts[0][0]), 3)},
               "runs": runs, "esp8266": esp, "alerts_total": len(alerts),
               "alerts_by_detector": dict(Counter(x["detector"] for x in alerts)),
               "alerts_by_type": dict(Counter(x["type"] for x in alerts)), "incidents": len(incidents),
               "load_test": load, "fault_isolation": iso_, "resources_session": session_res}
    (OUT / "edge_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
