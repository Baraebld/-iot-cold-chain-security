"""Task 3.6: alert correlation, resource sampler, edge query tool."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from raspberry_pi.alerts.correlate import correlate
from raspberry_pi.mqtt.storage import MessageStore
from raspberry_pi.tools import edge_query


def alert(i: int, t: str, typ: str, det: str, sev: str = "high", exp: str | None = "e1") -> dict[str, Any]:
    return {"alert_id": f"a{i}", "timestamp": f"2026-12-01T03:{t}Z", "type": typ, "detector": det,
            "severity": sev, "experiment_id": exp}


def test_correlation_groups_detectors_and_keeps_raw_alerts() -> None:
    raw = [alert(1, "00:00.000", "sequence_anomaly", "sequence_check", "medium"),
           alert(2, "00:01.000", "stale_timestamp", "timestamp_check"),
           alert(3, "01:30.000", "replay_segment", "duplicate_check", "critical"),
           alert(4, "00:30.000", "heartbeat", "heartbeat", "info"),
           alert(5, "00:40.000", "detector_health", "engine", "high", None),
           alert(6, "09:00.000", "power_state_mismatch", "energy_monitor"),               # > 120 s later
           alert(7, "00:05.000", "cycle_anomaly", "cycle_monitor", exp="e2")]
    before = json.dumps(raw, sort_keys=True)
    inc = correlate(raw, gap_s=120)
    assert json.dumps(raw, sort_keys=True) == before                                     # raw alerts untouched
    assert [(i["experiment_id"], i["n_alerts"], i["severity"]) for i in inc] == [
        ("e1", 3, "critical"), ("e2", 1, "high"), ("e1", 1, "high")]
    assert inc[0]["detectors"] == ["sequence_check", "timestamp_check", "duplicate_check"]
    assert inc[0]["alert_ids"] == ["a1", "a2", "a3"] and inc[0]["duration_s"] == 90.0
    assert [i["incident_id"] for i in inc] == ["inc-0001", "inc-0002", "inc-0003"]
    with pytest.raises(ValueError):
        correlate(raw, gap_s=0)


@pytest.mark.skipif(not Path("/proc/stat").exists(), reason="needs Linux /proc (runs on the Pi)")
def test_resource_sampler_reads_proc(tmp_path: Path) -> None:
    from raspberry_pi.tools import measure_resources as mr

    out = tmp_path / "r.csv"
    assert mr.main(["--out", str(out), "--interval", "0.2", "--duration", "0.7", "--units", "no-such-unit"]) == 0
    lines = out.read_text().splitlines()
    assert lines[0].split(",") == mr.FIELDS and len(lines) >= 5
    import os
    t = mr.proc_times(os.getpid())
    assert t is not None and t >= 0 and mr.proc_status(os.getpid())[0] > 0


def test_edge_query_reads_window(tmp_path: Path) -> None:
    db = tmp_path / "c.db"
    s = MessageStore(db)
    p = {"device_id": "fridge01-simulator", "run_id": "r1", "sequence": 1, "timestamp": "2026-12-01T03:00:00.000Z",
         "sim_time_s": 10.0, "temperature_c": 4.0}
    s.insert_valid("primary", "lab/fridge01/sensors/primary", "2026-12-01T03:00:00.050Z", p)
    s.insert_valid("primary", "lab/fridge01/sensors/primary", "2026-12-01T05:00:00.050Z", {**p, "sequence": 2})
    a = {**alert(1, "00:00.050", "sequence_anomaly", "sequence_check"), "emitted_time": "2026-12-01T03:00:00.060Z",
         "evidence": {"x": 1}, "reason": "r", "device_id": "fridge01-pi-detector", "run_id": "r1", "sequence": 1}
    s.insert_valid("alerts", "lab/fridge01/security/alerts", "2026-12-01T03:00:00.070Z", a)
    s.close()
    (tmp_path / "detect").mkdir()
    (tmp_path / "detect" / "detect_input_20261201.jsonl").write_text(
        json.dumps({"receive_time": "2026-12-01T03:00:00.050Z", "topic": "t", "valid": True, "message_type": "primary",
                    "payload_bytes": 1, "payload": p}) + "\n"
        + json.dumps({"receive_time": "2026-12-01T05:00:00.050Z", "topic": "t", "valid": True,
                      "message_type": "primary", "payload_bytes": 1, "payload": p}) + "\n", encoding="utf-8")
    out = edge_query.query(db, tmp_path / "detect", "2026-12-01T02:59:00Z", "2026-12-01T03:01:00Z", None,
                           journal=False)
    assert [m[2] for m in out["messages"]] == ["r1"] and out["messages"][0][3] == 1
    assert [x["alert_id"] for x in out["alerts"]] == ["a1"] and out["detect_input"] == {"r1": 1}


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
