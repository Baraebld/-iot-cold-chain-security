"""Defense 1 (Task 3.3) on synthetic streams."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from raspberry_pi.alerts.sink import MemoryAlertSink
from raspberry_pi.detection.engine import DetectionEngine
from raspberry_pi.detection.registry import DEFAULT_DETECTION_CONFIG, load_detection_config
from raspberry_pi.detection.sensor_integrity import (
    DuplicateCheckDetector,
    ReferenceCheckDetector,
    SequenceCheckDetector,
    TimestampCheckDetector,
)
from raspberry_pi.mqtt.ingestion import IngestedMessage
from shared.config_loader import REPO_ROOT

T0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
P, R = "lab/fridge01/sensors/primary", "lab/fridge01/sensors/reference"
DEV_REF = "fridge01-esp8266-ref"


def iso(t: float) -> str:
    d = T0 + timedelta(seconds=t)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def primary(t: float, temp: float, seq: int, run: str = "run-1", ts_offset: float = -0.01) -> IngestedMessage:
    return IngestedMessage(P, iso(t), True, "primary",
                           {"device_id": "fridge01-simulator", "run_id": run, "sequence": seq,
                            "timestamp": iso(t + ts_offset), "sim_time_s": 10.0 * seq, "temperature_c": temp})


def ref(t: float, temp: float | None, seq: int, boot: str = "b1", status: str = "ok", synced: bool = True,
        ts: str | None = "auto") -> IngestedMessage:
    return IngestedMessage(R, iso(t), True, "reference",
                           {"device_id": DEV_REF, "boot_id": boot, "sequence": seq,
                            "timestamp": (iso(t - 0.01) if ts == "auto" else ts) if synced else None,
                            "time_synced": synced, "temperature_c": temp if status == "ok" else None,
                            "humidity_pct": 40.0 if status == "ok" else None, "sensor_model": "DHT11",
                            "sensor_status": status, "consecutive_read_failures": 0 if status == "ok" else 3})


def tick(t: float) -> IngestedMessage:
    return IngestedMessage("$coldchain/tick", iso(t), True, "tick", None)


def run(dets: list[Any], msgs: list[IngestedMessage]) -> list[dict[str, Any]]:
    sink = MemoryAlertSink()
    eng = DetectionEngine(dets, sink, mode="replay", session_id="t")
    for m in msgs:
        eng.process(m)
    assert all(s.errors == 0 for s in eng.slots), eng.stats()
    return [a.to_payload() for a in sink.alerts]


def types(alerts: list[dict[str, Any]]) -> list[str]:
    return [a["type"] for a in alerts]


def coupled_stream(minutes: int, ref_c: list[float] | float, spoof_offset: float = 0.0, spoof_from_s: float = 0.0,
                   seed_noise: float = 0.1) -> list[IngestedMessage]:
    """Reference every 10 s (DHT11-like), primary every 10 s 3 s later = smoothed reference + noise (+ spoof)."""
    import random

    rnd = random.Random(7)
    msgs: list[IngestedMessage] = []
    n = minutes * 6
    vals = ref_c if isinstance(ref_c, list) else [ref_c] * n
    for k in range(n):
        t = 10.0 * k
        r = vals[k % len(vals)]
        msgs.append(ref(t, r, k + 1))
        last = [vals[j % len(vals)] for j in range(max(0, k - 5), k + 1)]
        p = sum(last) / len(last) + rnd.gauss(0, seed_noise)
        if t + 3 >= spoof_from_s and spoof_offset:
            p += spoof_offset
        msgs.append(primary(t + 3, round(p, 3), k + 1))
    return msgs


# ---------------------------------------------------------------------------------------- required cases
def test_dht11_steady_repeats_give_no_duplicate_or_replay_alert() -> None:
    msgs = coupled_stream(20, [6.0, 6.0, 6.0, 7.0, 6.0])
    alerts = run([DuplicateCheckDetector(), SequenceCheckDetector(), TimestampCheckDetector(),
                  ReferenceCheckDetector(tolerance_c=3.0)], msgs)
    assert alerts == []


def test_dht11_disconnected_gives_availability_alert_and_no_spoofing_alert() -> None:
    msgs = coupled_stream(5, 6.0)
    t = 300.0
    for k in range(12):   # 2 min disconnected, primary keeps going (and is even spoofed by +5 C meanwhile)
        msgs.append(ref(t + 10 * k, None, 31 + k, status="disconnected"))
        msgs.append(primary(t + 10 * k + 3, 11.0, 31 + k))
    alerts = run([ReferenceCheckDetector(tolerance_c=3.0)], msgs)
    assert types(alerts) == ["reference_unavailable"]
    a = alerts[0]
    assert a["severity"] == "low" and a["evidence"]["cause"] == "sensor_status disconnected"


def test_esp8266_reboot_new_boot_id_sequence_restart_is_not_an_anomaly() -> None:
    msgs = [ref(10.0 * k, 22.0, k + 1, boot="aaaa1111") for k in range(10)]
    msgs += [ref(200 + 10.0 * k, 22.0, k, boot="bbbb2222") for k in range(10)]   # sequence back to 0
    alerts = run([SequenceCheckDetector(), DuplicateCheckDetector(), TimestampCheckDetector()], msgs)
    assert alerts == []


def test_spoof_offset_1_5_not_detected_but_5_detected() -> None:
    base = 6.0
    small = run([ReferenceCheckDetector(tolerance_c=3.0)], coupled_stream(15, base, 1.5, spoof_from_s=300))
    assert "reference_disagreement" not in types(small)   # documented limitation: below the DHT11 tolerance
    big = run([ReferenceCheckDetector(tolerance_c=3.0)], coupled_stream(15, base, 5.0, spoof_from_s=300))
    d = [a for a in big if a["type"] == "reference_disagreement"]
    assert d and d[0]["severity"] == "high"
    ev = d[0]["evidence"]
    assert ev["difference_c"] > 3.0 and ev["tolerance_c"] == 3.0 and ev["window_s"] == 60
    for k in ("primary_raw_c", "reference_raw_c", "primary_smoothed_c", "reference_smoothed_c"):
        assert k in ev
    latency = (datetime.fromisoformat(d[0]["timestamp"][:-1] + "+00:00") - T0).total_seconds() - 300
    assert 0 < latency <= 120


# ---------------------------------------------------------------------------------------- (a) + (e) details
def test_no_fresh_reference_skips_comparison() -> None:
    det = ReferenceCheckDetector(tolerance_c=3.0)
    msgs = [ref(0, 6.0, 1)] + [primary(40 + 10 * k, 20.0, k + 1) for k in range(10)]  # ref 40+ s old
    alerts = run([det], msgs)
    assert "reference_disagreement" not in types(alerts) and det.comparisons == 0 and det.skipped_no_ref > 0


def test_silence_detected_by_ticks_and_recovery_needs_two_ok() -> None:
    msgs = [ref(10.0 * k, 22.0, k + 1) for k in range(5)]                  # last ref at 40 s
    msgs += [tick(40 + 5 * k) for k in range(1, 20)]                       # nothing but ticks until 135 s
    msgs += [ref(140, 22.0, 1, boot="new"), tick(145), ref(150, 22.0, 2, boot="new")]
    alerts = run([ReferenceCheckDetector()], msgs)
    assert types(alerts) == ["reference_unavailable", "reference_available"]
    first = alerts[0]
    assert "no reference message" in first["evidence"]["cause"]
    assert first["timestamp"] == iso(90)          # first tick with age > 45 s (40 + 50)
    assert alerts[1]["evidence"]["outage_s"] == pytest.approx(60, abs=0.01)


def test_unavailable_not_armed_without_any_reference() -> None:
    """Part 2 recordings have no reference sensor at all: no availability alerts there."""
    alerts = run([ReferenceCheckDetector()], [primary(10.0 * k, 4.0, k + 1) for k in range(30)] + [tick(400)])
    assert alerts == []


def test_invalid_flapping_keeps_one_outage() -> None:
    msgs, t = [], 0.0
    for k, st in enumerate(["ok", "invalid", "ok", "invalid", "ok", "invalid", "ok", "ok"]):
        msgs.append(ref(t, 22.0, k + 1, status=st))
        t += 10
    alerts = run([ReferenceCheckDetector()], msgs)
    assert types(alerts) == ["reference_unavailable", "reference_available"]


# ---------------------------------------------------------------------------------------- (b)
def test_stale_and_future_timestamps() -> None:
    det = TimestampCheckDetector(max_past_skew_s=30, max_future_skew_s=10)
    ok = [primary(10.0 * k, 4.0, k + 1, ts_offset=3.0) for k in range(5)]          # PC clock 3 s ahead: fine
    old = [primary(100 + k, 4.0, 50 + k, ts_offset=-86400) for k in range(5)]     # replayed from yesterday
    fut = [primary(200, 4.0, 99, ts_offset=60)]
    alerts = run([det], ok + old + fut)
    assert [(a["type"], a["evidence"]["direction"]) for a in alerts] == [("stale_timestamp", "old"),
                                                                         ("stale_timestamp", "future")]
    assert alerts[0]["evidence"]["skew_s"] == pytest.approx(86400, abs=0.01)


def test_reference_time_unsynced_info_once() -> None:
    msgs = [ref(10.0 * k, 22.0, k + 1, synced=False) for k in range(5)]
    msgs += [ref(100 + 10.0 * k, 22.0, k + 1, boot="b2", synced=False) for k in range(3)]  # reboot, still once
    alerts = run([TimestampCheckDetector()], msgs)
    assert types(alerts) == ["reference_time_unsynced"] and alerts[0]["severity"] == "info"


# ---------------------------------------------------------------------------------------- (c)
def test_sequence_repeated_decreasing_jump() -> None:
    legit = [primary(10.0 * k, 4.0, 101 + k) for k in range(20)]          # 101..120
    # 120 again = repeated; 5 (never seen, lower) = decreasing; 130 = jump of 10 > max_gap
    alerts = run([SequenceCheckDetector(max_gap=2, realert_s=0.001)],
                 legit + [primary(201, 4.0, 120), primary(202, 4.0, 5), primary(203, 4.0, 130)])
    assert [a["evidence"]["kind"] for a in alerts] == ["repeated", "decreasing", "jump"]


def test_sequence_small_gap_and_new_run_ok() -> None:
    msgs = [primary(10.0 * k, 4.0, s) for k, s in enumerate([1, 2, 3, 5, 6, 9])]   # gaps of 1 and 2: tolerated
    msgs += [primary(100 + k, 4.0, k + 1, run="run-2") for k in range(5)]           # new run starts at 1
    assert run([SequenceCheckDetector(max_gap=2)], msgs) == []


def test_naive_spoof_sequences_flagged_once_per_minute() -> None:
    msgs = []
    for k in range(60):    # legit continues 101.., naive attacker counts 1.. interleaved (same run_id)
        msgs += [primary(k * 0.5, 4.0, 101 + k), primary(k * 0.5 + 0.1, 4.0, k + 1)]
    alerts = run([SequenceCheckDetector()], [primary(-1, 4.0, 100)] + msgs)
    assert len(alerts) == 1 and alerts[0]["evidence"]["kind"] == "decreasing"


# ---------------------------------------------------------------------------------------- (d)
def test_duplicate_payload_and_reference_identity() -> None:
    m = primary(0, 4.123, 1)
    again = IngestedMessage(P, iso(5), True, "primary", dict(m.payload or {}))
    r1, r2 = ref(0, 6.0, 1), ref(10, 6.0, 2)                 # same temperature, different seq/timestamp: NOT dup
    r_dup = IngestedMessage(R, iso(12), True, "reference", dict(r1.payload or {}))
    alerts = run([DuplicateCheckDetector()], [m, again, r1, r2, r_dup])
    assert types(alerts) == ["duplicate_payload", "duplicate_payload"]
    assert alerts[1]["evidence"]["identity"] == "boot_id+sequence+timestamp"


def test_replay_segment_detected_constant_ignored() -> None:
    import random

    rnd = random.Random(3)
    vals = [round(4 + rnd.gauss(0, 0.1), 3) for _ in range(30)]
    msgs = [primary(10.0 * k, v, k + 1) for k, v in enumerate(vals)]
    msgs += [primary(400 + 10.0 * k, v, 31 + k) for k, v in enumerate(vals[5:15])]   # re-sent in a fresh envelope
    alerts = run([DuplicateCheckDetector()], msgs)
    assert types(alerts) == ["replay_segment"]
    stuck = [primary(10.0 * k, 4.0, k + 1) for k in range(40)]
    assert run([DuplicateCheckDetector()], stuck) == []


# ---------------------------------------------------------------------------------------- config
def test_config_loads_all_defense1_detectors_and_tolerance_matches_agreement_json() -> None:
    cfg = load_detection_config()
    assert cfg.source_path == DEFAULT_DETECTION_CONFIG and DEFAULT_DETECTION_CONFIG.parent.name == "config"
    names = [n for n, _ in cfg.detectors]
    assert {"reference_check", "timestamp_check", "sequence_check", "duplicate_check"} <= set(names)
    assert cfg.tick_interval_s == 5
    params = dict(cfg.detectors)["reference_check"]
    agreement = REPO_ROOT / params["agreement_source"]
    if not agreement.exists():   # the Pi deploy has no datasets/; the PC test checks it
        pytest.skip("reference_agreement.json not present")
    tol = json.loads(Path(agreement).read_text(encoding="utf-8"))["tolerance"]["tolerance_c"]
    assert params["tolerance_c"] == tol


def test_unpaired_runs_are_not_compared_with_the_reference() -> None:
    """Task 3.6: a standalone simulated run at 4 C next to a DHT11 in 25 C room air is not a spoof."""
    msgs = coupled_stream(10, 25.0, 0.0)
    msgs = [m if m.message_type != "primary" else
            primary(epoch_s(m), 4.0, m.payload["sequence"], run="energy-degraded-001") for m in msgs]
    det = ReferenceCheckDetector(tolerance_c=2.5, paired_run_id_pattern="(coupled|live-ref)-.*")
    assert types(run([det], msgs)) == [] and det.comparisons == 0 and det.skipped_unpaired > 0
    paired = [m if m.message_type != "primary" else
              primary(epoch_s(m), 4.0, m.payload["sequence"], run="live-ref-spoof-001") for m in msgs]
    det = ReferenceCheckDetector(tolerance_c=2.5, paired_run_id_pattern="(coupled|live-ref)-.*")
    assert "reference_disagreement" in types(run([det], paired))


def epoch_s(m: IngestedMessage) -> float:
    return (datetime.strptime(m.receive_time, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc) - T0).total_seconds()

