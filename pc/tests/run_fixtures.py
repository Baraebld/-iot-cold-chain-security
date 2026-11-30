"""Build a synthetic run folder: real simulator output + fake 'received at Pi' CSVs (no MQTT, no Pi)."""

from __future__ import annotations

import csv
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from pc.analysis.run_data import RECEIVED_FILES
from pc.simulation.params import SimulationParams
from pc.simulation.run_simulator import prepare_run_dir, run
from pc.tests.sim_helpers import default_params
from shared.config_loader import DEFAULT_CONFIG_PATH, load_config
from shared.timeutil import parse_iso_z, to_iso_z

APP = load_config(DEFAULT_CONFIG_PATH)
TOPIC_KEY = {APP.topic(k): k for k in RECEIVED_FILES}
VALUE_COLS = {"primary": ["temperature_c"], "controller": ["compressor_reported", "defrost_reported"],
              "energy": ["power_w", "energy_wh_cumulative"]}
ENVELOPE = ["id", "receive_time", "topic", "device_id", "run_id", "sequence", "timestamp", "sim_time_s"]


class _Recorder:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def publish(self, topic: str, payload: str) -> int:
        self.sent.append((topic, payload))
        return 0

    def close(self) -> None:
        pass


def make_run(root: Path, run_id: str = "fx-001", duration_s: float = 24 * 3600, latency_ms: float = 5.0,
             params: SimulationParams | None = None) -> Path:
    params = params or default_params()
    d = prepare_run_dir(root, run_id, overwrite=False)
    tr = _Recorder()
    res = run(params, APP, run_id, duration_s, speedup=0, run_dir=d, transport=tr)
    (d / "config" / "params_resolved.json").write_text(json.dumps(params.to_dict()), encoding="utf-8")
    meta: dict[str, Any] = {"run_id": run_id, "data_origin": "simulated", "attack": None, "reporter": "identity",
                            "completed": res.completed, "steps": res.steps, "speedup": 1000.0, "seed": params.seed,
                            "published": res.published, "acknowledged_total": len(tr.sent), "unacknowledged_total": 0,
                            "started_utc": "2026-11-30T00:00:00.000Z"}
    (d / "run_metadata.json").write_text(json.dumps(meta), encoding="utf-8")
    rows: dict[str, list[dict[str, Any]]] = {k: [] for k in RECEIVED_FILES}
    for i, (topic, payload) in enumerate(tr.sent, start=1):
        p = json.loads(payload)
        key = TOPIC_KEY[topic]
        rt = to_iso_z(parse_iso_z(p["timestamp"]) + timedelta(milliseconds=latency_ms))
        rows[key].append({"id": i, "receive_time": rt, "topic": topic, **p})
    for key, name in RECEIVED_FILES.items():
        write_received(d / name, key, rows[key])
    with (d / "received_invalid_messages.csv").open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerow(["id", "receive_time", "topic", "message_type", "reason"])
    off = {"offset_pi_minus_pc_s": 0.0, "uncertainty_s": 0.001}
    (d / "clock_offset.json").write_text(json.dumps({"before": off, "after": off}), encoding="utf-8")
    return d


def write_received(path: Path, key: str, rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=ENVELOPE + VALUE_COLS[key], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def read_received(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))
