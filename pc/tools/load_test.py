"""MQTT load test for the Pi edge pipeline (Task 3.6). SIMULATED load, not refrigerator data.

    .\\.venv\\Scripts\\python.exe -m pc.tools.load_test --rates 1 10 50 100 300 --step-s 60 \
        --out experiments/results/edge/load_test_sent.csv

For each rate R a separate run_id `load-r<R>-<stamp>` publishes valid primary-temperature messages (simulator
account, QoS 1, the normal topic) at R msg/s for --step-s seconds (sequence 1.., sim_time_s = 10 * sequence,
temperature 4.0 C + seeded noise). Every --probe-s seconds one message is sent under a fresh run_id
`load-r<R>-<stamp>-p<k>`: the Pi's heartbeat detector alerts on the first message of every run, so each probe
measures publish -> alert latency under that load. Normal operation is 0.3 msg/s (3 topics / 10 s at real time);
the speedup-1000 experiments publish ~300 msg/s.

Writes one row per step: rate, run_id, probe run_ids, wall window, messages sent / acked, achieved rate.
The Pi side (received, processed, dropped, latency, CPU/RAM) is analysed by pc.analysis.edge_report.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import random
import time
from datetime import datetime, timezone
from pathlib import Path

from pc.simulation.mqtt_publisher import MqttTransport
from shared.config_loader import ConfigError, load_config, load_credentials

log = logging.getLogger("load_test")
REPO = Path(__file__).resolve().parents[2]
FIELDS = ["rate_msg_s", "run_id", "probe_run_ids", "start_utc", "end_utc", "duration_s", "sent", "probes",
          "acked_after_close", "achieved_rate_msg_s", "seed"]


def iso(t: float | None = None) -> str:
    d = datetime.fromtimestamp(time.time() if t is None else t, timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def payload(device: str, run_id: str, seq: int, temp: float) -> str:
    return json.dumps({"device_id": device, "run_id": run_id, "sequence": seq, "timestamp": iso(),
                       "sim_time_s": 10.0 * seq, "temperature_c": temp}, separators=(",", ":"))


def run_step(tr: MqttTransport, topic: str, device: str, rate: float, step_s: float, probe_s: float, run_id: str,
             rnd: random.Random) -> dict[str, object]:
    t0 = time.perf_counter()
    start = iso()
    sent, probes, probe_ids = 0, 0, []
    next_probe = probe_s
    while True:
        el = time.perf_counter() - t0
        if el >= step_s:
            break
        due = int(el * rate) + 1 - sent
        for _ in range(max(0, due)):
            sent += 1
            tr.publish(topic, payload(device, run_id, sent, round(4.0 + rnd.gauss(0, 0.1), 3)))
        if el >= next_probe:
            probes += 1
            pid = f"{run_id}-p{probes}"
            probe_ids.append(pid)
            tr.publish(topic, payload(device, pid, 1, 4.0))
            next_probe += probe_s
        nxt = min(t0 + (sent / rate), t0 + next_probe, t0 + step_s)
        time.sleep(max(0.0, min(nxt - time.perf_counter(), 0.05)))
    dur = time.perf_counter() - t0
    return {"rate_msg_s": rate, "run_id": run_id, "probe_run_ids": " ".join(probe_ids), "start_utc": start,
            "end_utc": iso(), "duration_s": round(dur, 3), "sent": sent, "probes": probes,
            "achieved_rate_msg_s": round(sent / dur, 2)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rates", nargs="+", type=float, default=[1, 10, 50, 100, 300])
    ap.add_argument("--step-s", type=float, default=60.0)
    ap.add_argument("--probe-s", type=float, default=5.0)
    ap.add_argument("--pause-s", type=float, default=15.0, help="idle time between steps (lets queues drain)")
    ap.add_argument("--seed", type=int, default=3600)
    ap.add_argument("--out", default=str(REPO / "experiments" / "results" / "edge" / "load_test_sent.csv"))
    ap.add_argument("--app-config")
    ap.add_argument("--secrets")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)sZ %(levelname)s %(name)s: %(message)s",
                        datefmt="%Y-%m-%dT%H:%M:%S")
    logging.Formatter.converter = time.gmtime
    try:
        app = load_config(a.app_config)
        creds = load_credentials("simulator", a.secrets)
    except ConfigError as exc:
        log.error("%s", exc)
        return 2
    stamp = datetime.now(timezone.utc).strftime("%H%M%S")
    rnd = random.Random(a.seed)
    rows = []
    for rate in a.rates:
        run_id = f"load-r{rate:g}-{stamp}"
        tr = MqttTransport(app.broker.host, app.broker.port, creds, f"coldchain-load-{run_id}", app.broker.qos,
                           app.broker.keepalive_s)
        if not tr.wait_connected(10):
            log.error("no broker connection")
            return 2
        log.info("step %g msg/s for %.0f s as %s", rate, a.step_s, run_id)
        row = run_step(tr, app.topics["primary"], app.device_id, rate, a.step_s, a.probe_s, run_id, rnd)
        tr.close(timeout_s=120)
        row.update(acked_after_close=tr.acked, seed=a.seed)
        log.info("  sent %s (+%s probes) at %.1f msg/s, acked %d", row["sent"], row["probes"],
                 row["achieved_rate_msg_s"], tr.acked)
        rows.append(row)
        time.sleep(a.pause_s)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    log.info("wrote %s", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
