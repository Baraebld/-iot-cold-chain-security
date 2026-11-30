from __future__ import annotations

import math

import numpy as np
import pytest

from pc.simulation.temperature import (
    TemperatureSensor,
    derivative_c_per_s,
    equilibrium_temperature_c,
    step_temperature_c,
)
from pc.tests.sim_helpers import default_params

TH = default_params().thermal
DT = 10.0


def test_falls_when_compressor_on_rises_when_off() -> None:
    t0 = 4.0
    assert step_temperature_c(t0, TH, compressor_on=True, defrost_on=False, dt_s=DT) < t0
    assert step_temperature_c(t0, TH, compressor_on=False, defrost_on=False, dt_s=DT) > t0


def test_rises_faster_during_defrost_than_when_off() -> None:
    t0 = 4.0
    off = step_temperature_c(t0, TH, False, False, 600) - t0
    defrost = step_temperature_c(t0, TH, False, True, 600) - t0
    assert defrost > off > 0
    # rates from the parameter derivation: ~4 K/h OFF, ~9 K/h defrost near 4 C
    assert derivative_c_per_s(t0, TH, False, False) * 3600 == pytest.approx(4.0, abs=0.1)
    assert derivative_c_per_s(t0, TH, False, True) * 3600 == pytest.approx(9.0, abs=0.1)


def test_exact_solution_matches_fine_euler_integration() -> None:
    for comp, defr in [(True, False), (False, False), (False, True)]:
        t_exact = step_temperature_c(6.0, TH, comp, defr, dt_s=3600)
        t = 6.0
        for _ in range(36000):  # 0.1 s Euler steps
            t += derivative_c_per_s(t, TH, comp, defr) * 0.1
        assert t_exact == pytest.approx(t, abs=1e-3)


def test_step_is_consistent_across_dt() -> None:
    """One 600 s step == sixty 10 s steps (exact solution, no dt dependence)."""
    big = step_temperature_c(5.0, TH, True, False, 600)
    small = 5.0
    for _ in range(60):
        small = step_temperature_c(small, TH, True, False, 10)
    assert big == pytest.approx(small, abs=1e-9)


def test_relaxes_to_equilibrium() -> None:
    t_eq = equilibrium_temperature_c(TH, False, False)
    assert t_eq == TH.ambient_temperature_c
    t = step_temperature_c(4.0, TH, False, False, dt_s=50 * TH.tau_leak_s)
    assert math.isclose(t, t_eq, abs_tol=1e-6)


def test_sensor_noise_only_on_measurement_and_seeded() -> None:
    a = TemperatureSensor(0.1, np.random.default_rng(1))
    b = TemperatureSensor(0.1, np.random.default_rng(1))
    va = [a.measure(4.0) for _ in range(2000)]
    assert va == [b.measure(4.0) for _ in range(2000)]
    assert np.std(va) == pytest.approx(0.1, rel=0.1)
    assert np.mean(va) == pytest.approx(4.0, abs=0.01)
    assert TemperatureSensor(0.0, np.random.default_rng(1)).measure(4.0) == 4.0
