"""First-order thermal model of the refrigerator compartment (SIMULATED).

    dT/dt = (T_ambient - T) / tau_leak  -  cooling_rate * compressor  +  defrost_heat_rate * defrost

compressor, defrost are 0/1 and held constant within one time step. For constant inputs
the ODE is linear with the exact solution

    T(t + dt) = T_eq + (T(t) - T_eq) * exp(-dt / tau_leak),
    T_eq      = T_ambient + tau_leak * (defrost_heat_rate * defrost - cooling_rate * compressor)

which is used instead of explicit Euler: it is exact for any dt, unconditionally stable,
and needs no sub-stepping. T_eq is the temperature the compartment would settle at if
the inputs never changed.

The TRUE temperature has no noise. TemperatureSensor adds seeded Gaussian noise to make
the MEASURED value.
"""

from __future__ import annotations

import math

import numpy as np

from pc.simulation.params import ThermalParams


def derivative_c_per_s(temperature_c: float, p: ThermalParams, compressor_on: bool, defrost_on: bool) -> float:
    """dT/dt [K/s] for the given state (used for tests/analysis)."""
    return (
        (p.ambient_temperature_c - temperature_c) / p.tau_leak_s
        - p.cooling_rate_c_per_s * int(compressor_on)
        + p.defrost_heat_rate_c_per_s * int(defrost_on)
    )


def equilibrium_temperature_c(p: ThermalParams, compressor_on: bool, defrost_on: bool) -> float:
    drive = p.defrost_heat_rate_c_per_s * int(defrost_on) - p.cooling_rate_c_per_s * int(compressor_on)
    return p.ambient_temperature_c + p.tau_leak_s * drive


def step_temperature_c(temperature_c: float, p: ThermalParams, compressor_on: bool, defrost_on: bool,
                       dt_s: float) -> float:
    """Exact true temperature after dt_s with inputs held constant."""
    t_eq = equilibrium_temperature_c(p, compressor_on, defrost_on)
    return t_eq + (temperature_c - t_eq) * math.exp(-dt_s / p.tau_leak_s)


class TemperatureSensor:
    """Simulated temperature sensor: measured = true + N(0, std^2), from a seeded RNG."""

    def __init__(self, noise_std_c: float, rng: np.random.Generator) -> None:
        if noise_std_c < 0:
            raise ValueError("noise_std_c must be >= 0")
        self.noise_std_c = noise_std_c
        self._rng = rng

    def measure(self, true_temperature_c: float) -> float:
        if self.noise_std_c == 0:
            return true_temperature_c
        return true_temperature_c + float(self._rng.normal(0.0, self.noise_std_c))
