from __future__ import annotations

import pytest

from pc.simulation.compressor import Controller
from pc.tests.sim_helpers import default_params

P = default_params(defrost={"enabled": False})
TS, DF = P.thermostat, P.defrost


def test_hysteresis_thresholds() -> None:
    c = Controller(TS, DF)
    assert not c.update(0, 4.9).compressor_on          # inside band: stays OFF
    assert c.update(10, 5.01).compressor_on            # above setpoint+band: ON
    assert c.update(400, 3.5).compressor_on            # inside band: stays ON
    assert not c.update(410, 2.99).compressor_on       # below setpoint-band: OFF


def test_min_on_time_blocks_early_stop() -> None:
    c = Controller(TS, DF)
    c.update(0, 6.0)                                   # ON at t=0
    assert c.update(TS.min_on_s - 10, 0.0).compressor_on       # too early
    assert not c.update(TS.min_on_s, 0.0).compressor_on        # allowed at min_on


def test_min_off_time_blocks_early_restart() -> None:
    c = Controller(TS, DF)
    c.update(0, 6.0)
    c.update(TS.min_on_s, 0.0)                         # OFF at t=min_on
    t_off = TS.min_on_s
    assert not c.update(t_off + TS.min_off_s - 10, 9.0).compressor_on
    assert c.update(t_off + TS.min_off_s, 9.0).compressor_on


def test_chattering_input_cannot_cause_rapid_switching() -> None:
    """Measurement flipping across both thresholds every step: switches limited by min times."""
    c = Controller(TS, DF)
    t, dt = 0.0, 10.0
    for i in range(3600 // 10):
        c.update(t, 10.0 if i % 2 == 0 else -10.0)
        t += dt
    max_switches_per_hour = 2 * 3600 / (TS.min_on_s + TS.min_off_s)
    assert 0 < c.switch_count <= max_switches_per_hour + 1


def test_scheduled_defrost_forces_compressor_off_and_follows_grid() -> None:
    p = default_params()
    c = Controller(p.thermostat, p.defrost)
    first, dur, every = p.defrost.first_offset_s, p.defrost.duration_s, p.defrost.interval_s
    assert not c.update(first - 10, 4.0).defrost_on
    out = c.update(first, 9.0)  # warm, thermostat would want ON
    assert out.defrost_on and not out.compressor_on and out.defrost_source == "scheduled"
    assert c.update(first + dur - 10, 9.0).defrost_on
    assert not c.update(first + dur, 9.0).defrost_on
    assert c.update(first + every, 9.0).defrost_on     # next slot on the fixed grid


def test_defrost_start_deferred_until_min_on_satisfied() -> None:
    p = default_params()
    c = Controller(p.thermostat, p.defrost)
    first = p.defrost.first_offset_s
    c.update(first - 60, 9.0)                          # compressor ON 60 s before defrost due
    assert not c.update(first, 9.0).defrost_on         # still inside min ON -> deferred
    start = first - 60 + p.thermostat.min_on_s
    out = c.update(start, 9.0)
    assert out.defrost_on and not out.compressor_on


def test_override_hook_disabled_by_default_and_works_when_called() -> None:
    c = Controller(TS, DF)
    assert not c.overrides_active
    c.force_defrost(start_s=1000, duration_s=600)
    assert c.overrides_active
    assert not c.update(990, 4.0).defrost_on
    out = c.update(1000, 9.0)
    assert out.defrost_on and not out.compressor_on and out.defrost_source == "forced"
    assert c.update(1590, 9.0).defrost_on
    assert not c.update(1600, 9.0).defrost_on
    with pytest.raises(ValueError):
        c.force_defrost(0, 0)
