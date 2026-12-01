"""SIMULATED refrigerator: combines the thermal model, sensor, controller and energy meter.

Pure Python, no MQTT and no wall-clock time. Simulated time advances exactly dt_s per
step(): sim_time_s = step * dt_s. The relationship to wall time belongs to the runner
(Task 1.2): with a speedup factor S it calls step() every dt_s / S wall seconds
(S = 1 real time, S = 60 one simulated hour per wall minute).

One step(), from sim time t to t + dt:
  1. controller.update(t, measured(t))   -> compressor / defrost for [t, t + dt)
  2. true temperature integrated exactly over dt
  3. power for the interval, energy += power * dt
  4. the sensor measures the new true temperature (noise only on the measured value)
  5. return an immutable TrueState for time t + dt

TrueState is GROUND TRUTH (the simulator's actual state). The values later REPORTED over
MQTT are produced by a separate reporting layer (Task 1.2) and must never overwrite it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any

import numpy as np

from pc.simulation.compressor import Controller
from pc.simulation.energy import EnergyMeter, power_w
from pc.simulation.params import SimulationParams
from pc.simulation.temperature import TemperatureSensor, step_temperature_c


@dataclass(frozen=True)
class DegradedCompressor:
    """Fault override (Task 3.5): in [start_s, start_s + duration_s) the running compressor draws
    power_factor x its rated power and delivers only cooling_factor x its rated cooling (worn compressor,
    refrigerant leak, iced evaporator). The thermostat still controls it, so it runs longer."""

    start_s: float
    duration_s: float
    power_factor: float
    cooling_factor: float

    def covers(self, t: float) -> bool:
        return self.start_s <= t < self.start_s + self.duration_s


@dataclass(frozen=True, slots=True)
class TrueState:
    """Ground-truth record at the END of a step (sim_time_s).

    compressor_actual / defrost_actual / power_w describe the interval that just ended,
    [sim_time_s - dt_s, sim_time_s). measured_temperature_c is the sensor reading at
    sim_time_s (true value + noise).
    """

    step: int
    sim_time_s: float
    true_temperature_c: float
    measured_temperature_c: float
    compressor_actual: int
    defrost_actual: int
    power_w: float
    energy_wh_step: float
    energy_wh_cumulative: float
    defrost_source: str | None = None  # "scheduled" / "forced" / None (ground-truth label)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Refrigerator:
    def __init__(self, params: SimulationParams, seed: int | None = None) -> None:
        self.params = params
        self.seed = params.seed if seed is None else seed
        self.dt_s = params.dt_s
        self.step_index = 0
        self.true_temperature_c = params.thermal.initial_temperature_c
        self.sensor = TemperatureSensor(params.thermal.measurement_noise_std_c, np.random.default_rng(self.seed))
        self.controller = Controller(params.thermostat, params.defrost)
        self.meter = EnergyMeter()
        self.measured_temperature_c = self.sensor.measure(self.true_temperature_c)
        self._degraded: list[DegradedCompressor] = []
        self._thermal = params.thermal
        self._degraded_active = False

    @property
    def sim_time_s(self) -> float:
        return self.step_index * self.dt_s

    def force_defrost(self, start_s: float, duration_s: float) -> None:
        """OVERRIDE HOOK (Part 2; disabled by default). See pc.simulation.compressor."""
        self.controller.force_defrost(start_s, duration_s)

    def force_short_cycle(self, start_s: float, duration_s: float, on_s: float, off_s: float) -> None:
        """FAULT OVERRIDE (Task 3.4; disabled by default). See pc.simulation.compressor."""
        self.controller.force_short_cycle(start_s, duration_s, on_s, off_s)

    def force_degraded_compressor(self, start_s: float, duration_s: float, power_factor: float,
                                  cooling_factor: float) -> None:
        """FAULT OVERRIDE (Task 3.5; disabled by default). See DegradedCompressor."""
        if duration_s <= 0 or power_factor <= 0 or not 0 <= cooling_factor <= 1:
            raise ValueError("duration_s > 0, power_factor > 0, 0 <= cooling_factor <= 1")
        self._degraded.append(DegradedCompressor(float(start_s), float(duration_s), float(power_factor),
                                                 float(cooling_factor)))

    @property
    def fault_active(self) -> str | None:
        """Fault override that ran in the last step (ground-truth label), e.g. "short_cycle"."""
        if self._degraded_active:
            return "degraded_compressor"
        return self.controller.fault_active

    def step(self) -> TrueState:
        t = self.sim_time_s
        out = self.controller.update(t, self.measured_temperature_c)
        deg = next((w for w in self._degraded if w.covers(t)), None)
        self._degraded_active = deg is not None
        energy_p, self._thermal = self.params.energy, self.params.thermal
        if deg is not None:
            # rounded: 100 * 1.15 must be 115 W, not 114.99999999999999 (reports are rounded, ground truth is not)
            energy_p = replace(energy_p, compressor_power_w=round(energy_p.compressor_power_w * deg.power_factor, 6))
            self._thermal = replace(self._thermal,
                                    cooling_rate_c_per_s=self._thermal.cooling_rate_c_per_s * deg.cooling_factor)
        self.true_temperature_c = self._next_true_temperature_c(out.compressor_on, out.defrost_on)
        p = power_w(energy_p, out.compressor_on, out.defrost_on)
        e_step = self.meter.add(p, self.dt_s)
        self.step_index += 1
        self.measured_temperature_c = self.sensor.measure(self.true_temperature_c)
        return TrueState(
            step=self.step_index,
            sim_time_s=self.sim_time_s,
            true_temperature_c=self.true_temperature_c,
            measured_temperature_c=self.measured_temperature_c,
            compressor_actual=int(out.compressor_on),
            defrost_actual=int(out.defrost_on),
            power_w=p,
            energy_wh_step=e_step,
            energy_wh_cumulative=self.meter.cumulative_wh,
            defrost_source=out.defrost_source,
        )

    def _next_true_temperature_c(self, compressor_on: bool, defrost_on: bool) -> float:
        """True temperature at the end of this step (thermal model). Overridden by the reference-coupled mode
        (pc/simulation/reference_coupling.py), which drives it from the physical DHT11 instead."""
        return step_temperature_c(self.true_temperature_c, self._thermal, compressor_on, defrost_on, self.dt_s)

    def run(self, n_steps: int) -> list[TrueState]:
        return [self.step() for _ in range(n_steps)]

    def run_for(self, duration_s: float) -> list[TrueState]:
        return self.run(int(round(duration_s / self.dt_s)))
