"""Electrical power and energy of the SIMULATED refrigerator.

    power_w = standby_power_w
            + compressor_power_w      * compressor_on
            + defrost_heater_power_w  * defrost_on

Power is constant within a step, so the step energy is exact:
    energy_wh_step = power_w * dt_s / 3600
Units: W for power, Wh for energy (1 Wh = 3600 J).
"""

from __future__ import annotations

from pc.simulation.params import EnergyParams

SECONDS_PER_HOUR = 3600.0


def power_w(p: EnergyParams, compressor_on: bool, defrost_on: bool) -> float:
    return (
        p.standby_power_w
        + p.compressor_power_w * int(compressor_on)
        + p.defrost_heater_power_w * int(defrost_on)
    )


class EnergyMeter:
    """Accumulates energy; cumulative_wh is monotonically non-decreasing."""

    def __init__(self, initial_wh: float = 0.0) -> None:
        if initial_wh < 0:
            raise ValueError("initial_wh must be >= 0")
        self.cumulative_wh = initial_wh

    def add(self, power: float, dt_s: float) -> float:
        """Add power [W] held for dt_s [s]; return this step's energy [Wh]."""
        if power < 0 or dt_s < 0:
            raise ValueError("power and dt_s must be >= 0")
        step_wh = power * dt_s / SECONDS_PER_HOUR
        self.cumulative_wh += step_wh
        return step_wh
