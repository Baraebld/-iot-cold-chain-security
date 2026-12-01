"""Task 3.7: scoring rules of pc.analysis.evaluate (event level, window level, metrics, freeze check)."""

from __future__ import annotations

from typing import Any

import pytest

from pc.analysis import evaluate as ev


def alert(sim: float, det: str, typ: str, run: str = "x", **evidence: Any) -> dict[str, Any]:
    return {"sim_time_s": sim, "run_id": run, "detector": det, "type": typ, "reason": "r", "evidence": evidence,
            "timestamp": "2026-11-30T20:00:00.000Z"}


EXP = {"id": "x", "duration": 36000.0,
       "events": [{"type": "temperature_spoofing", "class": "spoofing", "start": 10800.0, "end": 14400.0}]}


def score(alerts: list[dict[str, Any]], exp: dict[str, Any] = EXP) -> dict[str, Any]:
    return ev.score_experiment(exp, alerts, None, sim_of=lambda a: (a["sim_time_s"], a.get("_mapped", False)))


def test_event_level_tp_latency_fp_and_wrong_type() -> None:
    s = score([alert(11000, "state_consistency", "state_consistency"),            # TP, latency 200
               alert(15000, "state_consistency", "state_consistency"),            # TP (grace), after the end
               alert(12000, "energy_monitor", "high_consumption"),                # inside, wrong type: not TP, not FP
               alert(30000, "cycle_monitor", "cycle_anomaly"),                    # outside grace: FP
               alert(5000, "heartbeat", "heartbeat")])                            # not a security alert
    c = s["events"]["combined"][0]
    assert c["detected"] and c["latency_sim_s"] == 200 and c["tp_alerts"] == 2 and c["detected_during_event"]
    assert s["fp"]["combined"] == 1 and s["other_in_window"]["combined"] == {"energy_monitor/high_consumption": 1}
    assert s["events"]["none"][0]["detected"] is False and s["fp"]["none"] == 0
    assert s["events"]["D3 energy"][0]["detected"] is False and s["fp"]["D3 energy"] == 0
    assert s["fp"]["D2 compressor / state"] == 1


def test_detected_only_after_the_end_and_grace_limit() -> None:
    s = score([alert(14500, "state_consistency", "state_consistency")])
    c = s["events"]["combined"][0]
    assert c["detected"] and not c["detected_during_event"]
    late = score([alert(14400 + ev.GRACE_SIM_S + 10, "state_consistency", "state_consistency")])
    assert not late["events"]["combined"][0]["detected"] and late["fp"]["combined"] == 1
    # a rolling-window alert stays attributed while its window still covers the event
    roll = score([alert(14400 + ev.GRACE_SIM_S + 10, "state_consistency", "state_consistency", window_s=21600)])
    assert roll["events"]["combined"][0]["detected"] and roll["fp"]["combined"] == 0


def test_wall_mapped_alert_just_before_start_counts() -> None:
    a = {**alert(10800 - 3, "timestamp_check", "stale_timestamp", run="baseline-004"), "_mapped": True}
    s = score([a])
    assert s["events"]["combined"][0]["detected"] and s["fp"]["combined"] == 0
    assert s["windows"]["combined"]["tp"] == 1 and s["windows"]["combined"]["fp"] == 0
    b = {**a, "_mapped": False}                       # the same time with the alert's own sim time is a FP
    assert score([b])["fp"]["combined"] == 1


def test_window_level_counts() -> None:
    s = score([alert(11000, "state_consistency", "state_consistency"), alert(30000, "cycle_monitor", "cycle_anomaly")])
    w = s["windows"]["combined"]
    # 60 windows of 600 s; event 10800-14400 = windows 18..23 (6 positive); grace 14400-21600 = 12 excluded
    assert (w["tp"], w["fn"], w["fp"], w["excluded_grace"]) == (1, 5, 1, 12)
    assert w["tn"] == 60 - 6 - 12 - 1


def test_aggregate_metrics() -> None:
    s = score([alert(11000, "state_consistency", "state_consistency"), alert(30000, "cycle_monitor", "cycle_anomaly")])
    ctrl = {"id": "c", "duration": 36000.0, "events": []}
    rows = ev.aggregate([(EXP, s), (ctrl, score([], ctrl))], "spoofing")
    m = next(r for r in rows if r["level"] == "event" and r["defense"] == "combined")
    assert (m["events"], m["detected"], m["recall"], m["tp_alerts"], m["fp_alerts"]) == (1, 1, 1.0, 1, 1)
    assert m["precision"] == 0.5 and m["f1"] == pytest.approx(0.6667, abs=1e-4) and m["fp_per_24_sim_h"] == 1.2
    w = next(r for r in rows if r["level"] == "window" and r["defense"] == "combined")
    assert w["fpr"] == round(1 / (60 - 6 - 12 + 60), 4)
    none = next(r for r in rows if r["level"] == "event" and r["defense"] == "none")
    assert none["recall"] == 0 and none["precision"] is None


def test_frozen_config_is_checked() -> None:
    info = ev.check_frozen(None)    # repo state must equal the tag (raises SystemExit otherwise)
    assert info["tag"] == ev.TAG and set(info["sha256"]) == set(ev.FROZEN_FILES)
