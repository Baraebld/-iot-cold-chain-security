"""Task 3.4: Defense 2 (compressor and controller-state monitoring) on synthetic streams."""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from raspberry_pi.alerts.sink import MemoryAlertSink
from raspberry_pi.detection.compressor_monitor import CycleMonitorDetector, StateConsistencyDetector
from raspberry_pi.detection.engine import DetectionEngine
from raspberry_pi.detection.registry import DETECTORS, load_detection_config
from raspberry_pi.mqtt.ingestion import IngestedMessage
from shared.config_loader import REPO_ROOT

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
DT = 10.0
CFG = dict(load_detection_config().detectors)


def iso(t: float) -> str:
    d = T0 + timedelta(seconds=t / 1000)   # speedup 1000: receive time follows sim time
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def _msg(mt: str, topic: str, t: float, seq: int, run: str, **vals: Any) -> IngestedMessage:
    return IngestedMessage(topic, iso(t), True, mt, {"device_id": "fridge01-simulator", "run_id": run, "sequence": seq,
                                                     "timestamp": iso(t), "sim_time_s": t, **vals})


def stream(hours: float, schedule: Callable[[float], tuple[int, int]], run: str = "run-1",
           rate: Callable[[float, int, int], float] | None = None,
           power: Callable[[float, int, int], float] | None = None, seed: int = 1) -> list[IngestedMessage]:
    """One step every 10 s: primary, controller, energy. Temperature follows the baseline rates of the reported
    state (ON -7.2, OFF +3.8, defrost +8.5 K/h) unless `rate` says otherwise; noise sigma 0.1 C."""
    rng = random.Random(seed)
    rate = rate or (lambda t, c, d: 8.5 if d else (-7.2 if c else 3.8))
    power = power or (lambda t, c, d: 5.0 + 100.0 * c + 300.0 * d)
    temp, out = 4.0, []
    for k in range(1, int(hours * 360) + 1):
        t = k * DT
        c, d = schedule(t)
        temp += rate(t, c, d) * DT / 3600
        out.append(_msg("primary", "lab/fridge01/sensors/primary", t, k, run,
                        temperature_c=round(temp + rng.gauss(0, 0.1), 3)))
        out.append(_msg("controller", "lab/fridge01/ctrl/telemetry", t, k, run, compressor_reported=c,
                        defrost_reported=d))
        out.append(_msg("energy", "lab/fridge01/energy", t, k, run, power_w=power(t, c, d),
                        energy_wh_cumulative=0.0))
    return out


def normal(t: float) -> tuple[int, int]:
    """ON 900 s / OFF 1700 s; a 1200 s defrost every 8 h (first at 6 h) with compressor OFF."""
    if (t - 21600) % 28800 < 1200 and t >= 21600:
        return 0, 1
    return (1, 0) if t % 2600 < 900 else (0, 0)


def run(msgs: list[IngestedMessage], names: tuple[str, ...] = ("cycle_monitor", "state_consistency"),
        **override: Any) -> list[dict[str, Any]]:
    dets = [DETECTORS[n](**{**CFG[n], **override.get(n, {})}) for n in names]
    sink = MemoryAlertSink()
    eng = DetectionEngine(dets, sink, mode="replay", session_id="t")
    for m in msgs:
        eng.process(m)
    assert all(s.errors == 0 for s in eng.slots), eng.stats()
    return [a.to_payload() for a in sink.alerts]


def kinds(alerts: list[dict[str, Any]]) -> list[str]:
    return [a["evidence"]["kind"] for a in alerts]


# ------------------------------------------------------------------------------------------------ normal behaviour
def test_normal_day_with_defrosts_raises_nothing() -> None:
    assert run(stream(26, normal)) == []


# ------------------------------------------------------------------------------------------------ cycle_anomaly
def test_short_cycling_gives_short_segments_and_excessive_switching() -> None:
    sched = lambda t: (1, 0) if 7200 <= t < 10800 and (t - 7200) % 120 < 60 else normal(t)  # noqa: E731
    al = run(stream(5, sched), names=("cycle_monitor",))
    assert {"on_too_short", "off_too_short", "excessive_switching"} <= set(kinds(al))
    assert all(a["type"] == "cycle_anomaly" for a in al)
    first: dict[str, dict[str, Any]] = {}
    for a, k in zip(al, kinds(al)):
        first.setdefault(k, a)
    # evidence: feature value and limit, inside the fault window, at most once per kind per sim-hour
    sw = first["excessive_switching"]["evidence"]
    assert sw["switches_last_hour"] > 8 and sw["max"] == 8 and 7200 <= sw["sim_time_s"] <= 10800
    assert first["on_too_short"]["evidence"]["on_duration_s"] == 60
    assert kinds(al).count("on_too_short") <= 2


def test_protection_respecting_short_cycle_is_still_detected() -> None:
    sched = lambda t: (1, 0) if 10800 <= t < 18000 and (t - 10800) % 540 < 240 else normal(t)  # noqa: E731
    k = set(kinds(run(stream(7, sched), names=("cycle_monitor",))))
    assert {"on_too_short", "off_too_short", "excessive_switching"} <= k


def test_compressor_on_continuously_is_reported_while_running() -> None:
    sched = lambda t: (1, 0) if 7200 <= t < 7200 + 3 * 3600 else normal(t)  # noqa: E731
    al = [a for a in run(stream(6, sched), names=("cycle_monitor",)) if a["evidence"]["kind"] == "on_too_long"]
    assert len(al) == 2                                   # once past 63 min, again one sim-hour later
    assert al[0]["evidence"]["ongoing"] is True and al[0]["evidence"]["on_duration_s"] > 3779.55
    assert al[0]["evidence"]["sim_time_s"] < 7200 + 3 * 3600


def test_defrost_too_long_and_too_frequent() -> None:
    long_ = lambda t: (0, 1) if 21600 <= t < 21600 + 5400 else normal(t)  # noqa: E731
    assert "defrost_too_long" in kinds(run(stream(9, long_), names=("cycle_monitor",)))
    extra = lambda t: (0, 1) if 30000 <= t < 31200 else normal(t)  # noqa: E731
    al = run(stream(10, extra), names=("cycle_monitor",))
    assert kinds(al) == ["defrost_too_frequent"]
    assert al[0]["evidence"]["interval_s"] == 30000 - 21600   # extra defrost 2.3 h after the scheduled one


def test_first_segment_is_censored_and_replayed_samples_are_ignored() -> None:
    # stream starts in the middle of a short ON segment: not an anomaly (we did not see its start)
    sched = lambda t: (1, 0) if t <= 100 else normal(t + 1000)  # noqa: E731
    msgs = stream(3, sched)
    assert run(msgs, names=("cycle_monitor",)) == []
    # an old controller sample replayed later is not a cycle observation
    ctl = [m for m in msgs if m.message_type == "controller"]
    assert run(msgs + [ctl[5], ctl[400]], names=("cycle_monitor",)) == []


def test_runs_are_tracked_separately() -> None:
    a, b = stream(3, normal, run="run-a"), stream(3, lambda t: normal(t + 1300), run="run-b", seed=2)
    mixed = [m for pair in zip(a, b) for m in pair]
    assert run(mixed) == []


# ------------------------------------------------------------------------------------------------ state_consistency
def test_reported_on_but_temperature_rising() -> None:
    # controller says ON all the time 2-3 h, physics says it is OFF (rising +3.8 K/h); power is faked consistently
    sched = lambda t: (1, 0) if 7200 <= t < 10800 else normal(t)  # noqa: E731
    rate = lambda t, c, d: 3.8 if 7200 <= t < 10800 else (8.5 if d else (-7.2 if c else 3.8))  # noqa: E731
    al = run(stream(4, sched, rate=rate), names=("state_consistency",))
    assert kinds(al) == ["on_but_rising"]
    ev = al[0]["evidence"]
    assert ev["slope_k_per_h"] > 1.0 and ev["reported_compressor"] == [1] and ev["window_s"] == 600
    assert 7200 + 540 <= ev["sim_time_s"] <= 7200 + 900


def test_reported_off_but_temperature_falling() -> None:
    sched = lambda t: (0, 0) if 7200 <= t < 10800 else normal(t)  # noqa: E731
    rate = lambda t, c, d: -7.2 if 7200 <= t < 10800 else (8.5 if d else (-7.2 if c else 3.8))  # noqa: E731
    k = kinds(run(stream(4, sched, rate=rate), names=("state_consistency",)))
    assert k == ["off_but_falling"]


def test_defrost_like_rise_while_defrost_reported_off() -> None:
    sched = lambda t: (0, 0) if 7200 <= t < 9000 else normal(t)  # noqa: E731
    rate = lambda t, c, d: 8.5 if 7200 <= t < 9000 else (8.5 if d else (-7.2 if c else 3.8))  # noqa: E731
    al = run(stream(3, sched, rate=rate), names=("state_consistency",))
    assert kinds(al) == ["defrost_like_rise_unreported"]
    assert al[0]["evidence"]["reported_defrost"] == [0] and al[0]["evidence"]["slope_k_per_h"] > 7.0


def test_heater_power_while_defrost_reported_off() -> None:
    pw = lambda t, c, d: 305.0 if 7200 <= t < 7300 else 5.0 + 100.0 * c + 300.0 * d  # noqa: E731
    al = run(stream(3, normal, power=pw), names=("state_consistency",))
    assert kinds(al) == ["heater_power_unreported"]
    ev = al[0]["evidence"]
    assert ev["power_w"] == 305.0 and ev["reported_defrost"] == 0 and ev["sim_time_s"] == 7210.0


def test_single_power_glitch_and_meter_error_tolerated() -> None:
    pw = lambda t, c, d: (305.0 if t == 7200 else 5.0 + 100.0 * c + 300.0 * d) * 1.1  # noqa: E731  10 % meter error
    assert run(stream(3, normal, power=pw), names=("state_consistency",)) == []


def test_power_mismatch_compressor_power_while_reported_off() -> None:
    pw = lambda t, c, d: 105.0 if 7200 <= t < 9000 else 5.0 + 100.0 * c + 300.0 * d  # noqa: E731
    assert "power_mismatch" in kinds(run(stream(3, normal, power=pw), names=("state_consistency",)))


# ------------------------------------------------------------------------------------------------ config
def test_config_bounds_follow_baseline_stats() -> None:
    b = json.loads((REPO_ROOT / "datasets" / "processed" / "baseline_stats.json").read_text(encoding="utf-8"))
    c, cyc = b["compressor"], CFG["cycle_monitor"]
    on, off, de = c["on_duration_s"], c["off_duration_s"], b["defrost"]
    assert cyc["on_min_s"] == pytest.approx(0.5 * on["normal_cycle"]["p1"])
    assert cyc["off_min_s"] == pytest.approx(0.5 * off["normal_cycle"]["p1"])
    assert cyc["on_max_s"] == pytest.approx(1.5 * max(on["normal_cycle"]["p99"], on["post_defrost_recovery"]["p99"]))
    assert cyc["off_max_s"] == pytest.approx(1.5 * max(off["normal_cycle"]["p99"], off["containing_defrost"]["p99"]))
    assert cyc["switches_per_hour_max"] == 2 * c["switches_per_hour"]["p99"]
    assert cyc["defrost_min_s"] == 0.5 * de["duration_s"]["p1"] and cyc["defrost_max_s"] == 1.5 * de["duration_s"]["p99"]
    assert cyc["defrost_interval_min_s"] == pytest.approx(0.5 * de["interval_between_starts_s"]["p1"])
    assert cyc["defrost_interval_max_s"] == pytest.approx(1.5 * de["interval_between_starts_s"]["p99"])
    st, r = CFG["state_consistency"], b["temperature"]["rate_of_change_10min_k_per_h"]
    assert st["on_rising_k_per_h"] > r["compressor_on"]["max"] and st["off_falling_k_per_h"] < r["compressor_off"]["min"]
    assert r["compressor_off"]["p99"] < st["defrost_like_k_per_h"] < r["defrost"]["mean"]
    levels = sorted(lv["power_w"] for lv in b["power"]["levels"])
    assert levels == [st["standby_power_w"], st["standby_power_w"] + st["compressor_power_w"],
                      st["standby_power_w"] + st["heater_power_w"]]
    assert st["power_tolerance_w"] < min(b2 - a2 for a2, b2 in zip(levels, levels[1:])) / 2


@pytest.mark.parametrize("cls, kw", [
    (CycleMonitorDetector, {**CFG["cycle_monitor"], "on_min_s": 5000}),
    (StateConsistencyDetector, {"window_s": 0}),
    (StateConsistencyDetector, {"power_k": 5}),
])
def test_invalid_params(cls: type, kw: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        cls(**kw)
