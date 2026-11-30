from __future__ import annotations

import dataclasses

import pytest

from pc.simulation.refrigerator import Refrigerator, TrueState
from pc.tests.sim_helpers import default_params, runs

HOUR, DAY = 3600, 86400


@pytest.fixture(scope="module")
def week() -> tuple[Refrigerator, list[TrueState]]:
    fridge = Refrigerator(default_params())
    return fridge, fridge.run_for(7 * DAY)


def test_truestate_is_immutable_and_has_required_fields() -> None:
    s = Refrigerator(default_params()).step()
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.true_temperature_c = 0.0  # type: ignore[misc]
    for f in ("sim_time_s", "true_temperature_c", "measured_temperature_c", "compressor_actual",
              "defrost_actual", "power_w", "energy_wh_cumulative"):
        assert f in s.to_dict()
    assert s.sim_time_s == 10 and s.step == 1


def test_sim_time_is_fixed_steps() -> None:
    f = Refrigerator(default_params())
    states = f.run(100)
    assert [s.sim_time_s for s in states] == [10.0 * (i + 1) for i in range(100)]


def test_temperature_direction_follows_actual_state(week: tuple[Refrigerator, list[TrueState]]) -> None:
    _, states = week
    prev = default_params().thermal.initial_temperature_c
    rise_off, rise_defrost = [], []
    for s in states:
        d = s.true_temperature_c - prev
        if s.compressor_actual:
            assert d < 0
        elif s.defrost_actual:
            assert d > 0
            rise_defrost.append(d)
        else:
            assert d > 0
            rise_off.append(d)
        prev = s.true_temperature_c
    assert sum(rise_defrost) / len(rise_defrost) > sum(rise_off) / len(rise_off)


def test_never_compressor_and_defrost_together(week: tuple[Refrigerator, list[TrueState]]) -> None:
    _, states = week
    assert not any(s.compressor_actual and s.defrost_actual for s in states)


def test_min_on_off_respected_and_switch_rate(week: tuple[Refrigerator, list[TrueState]]) -> None:
    fridge, states = week
    ts = fridge.params.thermostat
    intervals = runs(states, "compressor_actual", fridge.dt_s)
    inner = intervals[1:-1]  # first/last may be truncated by the run window
    on = [e - s for v, s, e in inner if v == 1]
    off = [e - s for v, s, e in inner if v == 0]
    assert min(on) >= ts.min_on_s
    assert min(off) >= ts.min_off_s
    switches = len(intervals) - 1
    per_hour = switches / (7 * 24)
    print(f"\ncompressor: {switches} switches in 7 days = {per_hour:.2f}/h; "
          f"ON {min(on)/60:.1f}-{max(on)/60:.1f} min, OFF {min(off)/60:.1f}-{max(off)/60:.1f} min")
    assert 1.0 <= per_hour <= 6.0  # realistic cycling, no oscillation


def test_duty_cycle_and_defrost_schedule(week: tuple[Refrigerator, list[TrueState]]) -> None:
    fridge, states = week
    duty = sum(s.compressor_actual for s in states) / len(states)
    assert 0.25 <= duty <= 0.5
    defrosts = [x for x in runs(states, "defrost_actual", fridge.dt_s) if x[0] == 1]
    assert len(defrosts) == 21  # 6 h, 14 h, 22 h, ... over 7 days
    for _, s, e in defrosts:
        assert e - s == pytest.approx(fridge.params.defrost.duration_s)
    assert {s.defrost_source for s in states if s.defrost_actual} == {"scheduled"}


def test_energy_monotonic_and_equals_power_integral(week: tuple[Refrigerator, list[TrueState]]) -> None:
    fridge, states = week
    cum = [s.energy_wh_cumulative for s in states]
    assert all(b >= a for a, b in zip(cum, cum[1:]))
    integral_wh = sum(s.power_w * fridge.dt_s for s in states) / 3600
    assert cum[-1] == pytest.approx(integral_wh, rel=1e-9)
    en = fridge.params.energy
    from_states = (
        en.standby_power_w * len(states)
        + en.compressor_power_w * sum(s.compressor_actual for s in states)
        + en.defrost_heater_power_w * sum(s.defrost_actual for s in states)
    ) * fridge.dt_s / 3600
    assert cum[-1] == pytest.approx(from_states, rel=1e-9)
    kwh_per_day = cum[-1] / 7 / 1000
    print(f"\nenergy: {kwh_per_day:.2f} kWh/day")
    assert 0.8 <= kwh_per_day <= 2.0


def test_seven_day_run_plausible_range(week: tuple[Refrigerator, list[TrueState]]) -> None:
    _, states = week
    assert len(states) == 7 * DAY // 10
    after_start = [s.true_temperature_c for s in states if s.sim_time_s > HOUR]
    print(f"\ntrue temperature after 1 h: {min(after_start):.2f} .. {max(after_start):.2f} C")
    assert 2.0 <= min(after_start) and max(after_start) <= 10.0
    assert all(-5.0 < s.measured_temperature_c < 15.0 for s in states)


def test_same_seed_identical_different_seed_differs() -> None:
    p = default_params()
    a = Refrigerator(p).run_for(DAY)
    b = Refrigerator(p).run_for(DAY)
    c = Refrigerator(p, seed=p.seed + 1).run_for(DAY)
    assert a == b
    assert [s.measured_temperature_c for s in a] != [s.measured_temperature_c for s in c]


def test_noise_free_measurement_equals_truth() -> None:
    f = Refrigerator(default_params(thermal={"measurement_noise_std_c": 0.0}))
    assert all(s.measured_temperature_c == s.true_temperature_c for s in f.run(500))


def test_override_hook_unused_by_default_and_changes_truth_only_when_called() -> None:
    p = default_params()
    normal = Refrigerator(p)
    assert not normal.controller.overrides_active
    forced = Refrigerator(p)
    forced.force_defrost(start_s=2 * HOUR, duration_s=30 * 60)
    a, b = normal.run_for(4 * HOUR), forced.run_for(4 * HOUR)
    window = [s for s in b if 2 * HOUR + 600 < s.sim_time_s <= 2 * HOUR + 1800]
    assert window and all(s.defrost_actual == 1 and s.compressor_actual == 0 for s in window)
    assert {s.defrost_source for s in window} == {"forced"}
    assert a[:700] == b[:700]  # identical before the override window
