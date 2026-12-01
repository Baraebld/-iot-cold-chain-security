"""Task 3.5: Defense 3 (energy anomaly detection) on synthetic streams + the energy calculations."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from raspberry_pi.alerts.sink import MemoryAlertSink
from raspberry_pi.detection.energy_monitor import EnergyMonitorDetector
from raspberry_pi.detection.engine import DetectionEngine
from raspberry_pi.detection.registry import load_detection_config
from raspberry_pi.mqtt.ingestion import IngestedMessage
from shared.config_loader import REPO_ROOT

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
DT = 10.0
CFG = dict(load_detection_config().detectors)["energy_monitor"]


def iso(t: float) -> str:
    d = T0 + timedelta(seconds=t / 1000)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def _msg(mt: str, topic: str, t: float, seq: int, run: str, **vals: Any) -> IngestedMessage:
    return IngestedMessage(topic, iso(t), True, mt, {"device_id": "fridge01-simulator", "run_id": run, "sequence": seq,
                                                     "timestamp": iso(t), "sim_time_s": t, **vals})


def normal(t: float) -> tuple[int, int]:
    """ON 900 s / OFF 1700 s; a 1200 s defrost every 8 h (first at 6 h); recovery ON 1500 s after it."""
    if t >= 21600 and (t - 21600) % 28800 < 1200:
        return 0, 1
    if t >= 21600 and 1200 <= (t - 21600) % 28800 < 2700:
        return 1, 0
    return (1, 0) if t % 2600 < 900 else (0, 0)


def stream(hours: float, schedule: Callable[[float], tuple[int, int]] = normal, run: str = "run-1",
           power: Callable[[float, int, int], float] | None = None,
           energy_step: Callable[[float, float], float] | None = None,
           report: Callable[[float, tuple[int, int]], tuple[int, int]] | None = None,
           skip: Callable[[float], bool] = lambda t: False) -> list[IngestedMessage]:
    """Primary, controller and energy every 10 s; cumulative energy integrates the reported power exactly
    (rounded to 4 decimals like the simulator) unless energy_step overrides the increment."""
    power = power or (lambda t, c, d: 5.0 + 100.0 * c + 300.0 * d)
    e, out = 0.0, []
    for k in range(1, int(hours * 360) + 1):
        t = k * DT
        c, d = schedule(t)
        pw = power(t, c, d)
        e += energy_step(t, pw) if energy_step else pw * DT / 3600.0
        if skip(t):
            continue
        rc, rd = report(t, (c, d)) if report else (c, d)
        out.append(_msg("primary", "lab/fridge01/sensors/primary", t, k, run, temperature_c=4.0 + 0.001 * (k % 7)))
        out.append(_msg("controller", "lab/fridge01/ctrl/telemetry", t, k, run, compressor_reported=rc,
                        defrost_reported=rd))
        out.append(_msg("energy", "lab/fridge01/energy", t, k, run, power_w=pw, energy_wh_cumulative=round(e, 4)))
    return out


def run(msgs: list[IngestedMessage], **override: Any) -> list[dict[str, Any]]:
    sink = MemoryAlertSink()
    eng = DetectionEngine([EnergyMonitorDetector(**{**CFG, **override})], sink, mode="replay", session_id="t")
    for m in msgs:
        eng.process(m)
    assert all(s.errors == 0 for s in eng.slots), eng.stats()
    return [a.to_payload() for a in sink.alerts]


def kinds(alerts: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(a["type"], a["evidence"]["kind"]) for a in alerts]


# ------------------------------------------------------------------------------------------------ normal
def test_normal_two_days_with_defrosts_raise_nothing() -> None:
    assert run(stream(50)) == []


# ------------------------------------------------------------------------------------------------ calculations
def test_energy_calculation_matches_simulator_formula() -> None:
    """dE = P * dt / 3600 Wh: 105 W for 10 s = 0.2917 Wh (control-001, first message)."""
    det = EnergyMonitorDetector(**CFG)
    assert det.expected_power(1, 0) == 105.0 and det.expected_power(0, 1) == 305.0 and det.expected_power(0, 0) == 5.0
    msgs = [_msg("energy", "e", 10.0, 1, "r", power_w=105.0, energy_wh_cumulative=0.2917),
            _msg("energy", "e", 20.0, 2, "r", power_w=105.0, energy_wh_cumulative=0.5833)]
    assert run(msgs) == []
    # a whole day of 4-decimal rounding never accumulates into an alert (checked per step, not cumulatively)
    assert run(stream(24, power=lambda t, c, d: 5.0 + 100.0 * c + 300.0 * d + 0.37)) == []


def test_cumulative_decrease_is_invalid() -> None:
    step = lambda t, p: -1.0 if t == 3600 else p * DT / 3600  # noqa: E731
    al = run(stream(2, energy_step=step))
    assert ("energy_telemetry_invalid", "cumulative_decrease") in kinds(al)
    ev = next(a for a in al if a["evidence"]["kind"] == "cumulative_decrease")["evidence"]
    assert ev["current_wh"] < ev["previous_wh"] and ev["sim_time_s"] == 3600


@pytest.mark.parametrize("factor, hint", [(1000.0, "mWh"), (3600.0, "J"), (1 / 1000, None), (1.5, None)])
def test_integration_mismatch_with_unit_hint(factor: float, hint: str | None) -> None:
    step = lambda t, p: p * DT / 3600 * (factor if 7200 <= t < 7300 else 1.0)  # noqa: E731
    al = [a for a in run(stream(3, energy_step=step)) if a["evidence"]["kind"] == "integration_mismatch"]
    assert al and al[0]["evidence"]["sim_time_s"] == 7200
    h = al[0]["evidence"]["unit_hint"]
    assert (hint is None and h is None) or (hint is not None and hint in h)


def test_gap_in_messages_is_checked_against_bounds_only() -> None:
    skip = lambda t: 3600 < t <= 3660  # noqa: E731  six messages lost
    assert run(stream(2, skip=skip)) == []
    jump = lambda t, p: 500.0 if t == 3650 else p * DT / 3600  # noqa: E731  500 Wh in 70 s: impossible below 1000 W
    al = run(stream(2, skip=skip, energy_step=jump))
    assert kinds(al)[0] == ("energy_telemetry_invalid", "integration_mismatch") and al[0]["evidence"]["gap"]


def test_power_out_of_range() -> None:
    pw = lambda t, c, d: 5000.0 if t == 3600 else 5.0 + 100.0 * c + 300.0 * d  # noqa: E731
    assert ("energy_telemetry_invalid", "power_out_of_range") in kinds(run(stream(2, power=pw)))


# ------------------------------------------------------------------------------------------------ power vs state
def test_power_state_mismatch_heater_while_reported_cooling() -> None:
    rep = lambda t, s: (1, 0) if 7200 <= t < 9000 else s  # noqa: E731  heater really on, compressor reported
    sched = lambda t: (0, 1) if 7200 <= t < 9000 else normal(t)  # noqa: E731
    al = run(stream(4, schedule=sched, report=rep), window_1h_max_wh=1000, window_6h_max_wh=2000,
             window_24h_max_wh=5000)
    assert kinds(al) == [("power_state_mismatch", "measured_heater")]
    ev = al[0]["evidence"]
    assert ev["sim_time_s"] == 7210 and ev["expected_power_w"] == 105 and ev["power_w"] == 305
    assert ev["context"]["reported_state"] == {"compressor": 1, "defrost": 0}


def test_single_step_power_glitch_ignored() -> None:
    pw = lambda t, c, d: 305.0 if t == 7200 else 5.0 + 100.0 * c + 300.0 * d  # noqa: E731
    assert run(stream(3, power=pw)) == []


# ------------------------------------------------------------------------------------------------ consumption
def stuck_heater(t: float) -> tuple[int, int]:
    return (0, 1) if 7200 <= t < 12600 else normal(t)


def test_stuck_heater_high_and_continuous_consumption_with_context() -> None:
    al = run(stream(8, schedule=stuck_heater))
    k = kinds(al)
    assert ("high_consumption", "window_1h") in k and ("continuous_consumption", "sustained_power") in k
    hi = next(a for a in al if a["type"] == "high_consumption")["evidence"]
    assert hi["energy_wh"] > 214.58 and 7200 < hi["sim_time_s"] <= 12600 and hi["window_s"] == 3600
    ctx = hi["context"]
    assert ctx["reported_state"] == {"compressor": 0, "defrost": 1}
    assert any(tr["defrost"] == 1 and tr["sim_time_s"] == 7200 for tr in ctx["recent_controller_transitions"])
    assert set(ctx["temperature_last_hour_c"]) >= {"now", "first", "min", "max"}
    co = next(a for a in al if a["type"] == "continuous_consumption")["evidence"]
    assert co["active_s"] > 4962.5


def test_degraded_compressor_energy_accumulation() -> None:
    """From 2 h on the compressor runs 45 min of every 52 min at 120 W: within the power tolerance, but the
    6 h and 24 h energy grow far above the normal maximum."""
    sched = lambda t: ((1, 0) if t % 3120 < 2700 else (0, 0)) if t >= 7200 else normal(t)  # noqa: E731
    pw = lambda t, c, d: 5.0 + (120.0 if t >= 7200 else 100.0) * c + 300.0 * d  # noqa: E731
    al = run(stream(27, schedule=sched, power=pw))
    k = kinds(al)
    assert ("energy_accumulation", "window_6h") in k and ("energy_accumulation", "window_24h") in k
    assert not any(t == "power_state_mismatch" for t, _ in k)
    six = next(a for a in al if a["evidence"]["kind"] == "window_6h")["evidence"]
    assert six["energy_wh"] > 513.89 and six["mean_power_w"] > 85


def test_windows_need_complete_history_and_runs_are_separate() -> None:
    a = stream(2, run="run-a")
    b = stream(2, run="run-b", schedule=stuck_heater)
    al = run([m for pair in zip(a, b) for m in pair])
    assert {x["run_id"] for x in al} <= {"run-b"}
    # a 1 h window is only evaluated after one sim-hour of data
    assert all(x["sim_time_s"] >= 3600 for x in al if x["type"] == "high_consumption")


def test_replayed_old_sample_is_not_an_observation() -> None:
    msgs = stream(2)
    old = [m for m in msgs if m.message_type == "energy"][10]
    assert run(msgs + [old]) == []


# ------------------------------------------------------------------------------------------------ config
def test_config_limits_follow_energy_baseline() -> None:
    b = json.loads((REPO_ROOT / "datasets" / "processed" / "energy_baseline.json").read_text(encoding="utf-8"))
    r = b["rolling_energy_wh"]
    assert CFG["window_1h_max_wh"] == pytest.approx(1.25 * r["1h"]["max"], abs=0.01)
    assert CFG["window_6h_max_wh"] == pytest.approx(1.25 * r["6h"]["max"], abs=0.01)
    assert CFG["window_24h_max_wh"] == pytest.approx(1.25 * r["24h"]["max"], abs=0.01)
    assert CFG["continuous_max_s"] == pytest.approx(1.25 * b["longest_active_s"]["max"])
    assert CFG["active_power_w"] == b["active_power_threshold_w"]
    res = b["integration_residual_wh"]
    assert max(abs(res["min"]), abs(res["max"])) < CFG["integration_abs_tol_wh"]
    levels = sorted(float(k) for k in b["power_levels_w"])
    assert levels == [CFG["standby_power_w"], CFG["standby_power_w"] + CFG["compressor_power_w"],
                      CFG["standby_power_w"] + CFG["heater_power_w"]]
    assert CFG["max_plausible_power_w"] > 2 * max(levels)


@pytest.mark.parametrize("kw", [{"window_1h_max_wh": 0}, {"window_6h_max_wh": 100}, {"power_k": 0}])
def test_invalid_params(kw: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        EnergyMonitorDetector(**{**CFG, **kw})
