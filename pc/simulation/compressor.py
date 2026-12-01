"""Refrigerator controller (SIMULATED): hysteresis thermostat + compressor protection +
timer defrost, plus the documented override hook for Part 2.

Rules, evaluated once per step at sim time t with the MEASURED temperature:

1. Compressor protection: the compressor may only switch OFF after it has been ON for
   >= min_on_s, and only switch ON after it has been OFF for >= min_off_s.
2. Defrost: scheduled at first_offset_s, then every interval_s (fixed grid, no drift),
   lasting duration_s. While defrost is active the compressor is forced OFF and the
   heater is ON. Compressor and heater are therefore never ON together (no physically
   inconsistent state). If a defrost becomes due while the compressor is inside its
   minimum ON time, defrost start is deferred until the compressor may stop (at most
   min_on_s). Rule 1 thus holds for every switch, including defrost-forced ones.
3. Thermostat (only when no defrost): ON if measured > setpoint + band,
   OFF if measured < setpoint - band, otherwise keep the current state.

Override hook (Part 2 only, DISABLED by default):
    controller.force_defrost(start_s, duration_s)
requests an extra defrost window [start_s, start_s + duration_s) on top of the schedule,
e.g. to model a manipulated controller forcing heating. Nothing in Part 1 calls it.
Forced windows obey the same safety rules (compressor OFF while heating, min ON before
stopping). The controller records whether each defrost was scheduled or forced
(`defrost_source`), so experiments can label ground truth.

Fault override (Task 3.4, DISABLED by default):
    controller.force_short_cycle(start_s, duration_s, on_s, off_s)
models a PHYSICAL controller fault - a chattering relay / failed protection timer: inside the window the
compressor is switched ON for on_s and OFF for off_s alternately, ignoring the thermostat AND the minimum ON/OFF
protection (that is the fault). A defrost (scheduled or forced) still takes precedence. `fault_active` names the
fault running in the last update() ("short_cycle" or None) so experiments can label ground truth.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from pc.simulation.params import DefrostParams, ThermostatParams


@dataclass(frozen=True)
class ForcedDefrost:
    """Override request: defrost window [start_s, start_s + duration_s)."""

    start_s: float
    duration_s: float

    def covers(self, t: float) -> bool:
        return self.start_s <= t < self.start_s + self.duration_s

    @property
    def end_s(self) -> float:
        return self.start_s + self.duration_s


@dataclass(frozen=True)
class ShortCycle:
    """Fault override: compressor ON on_s / OFF off_s alternately in [start_s, start_s + duration_s)."""

    start_s: float
    duration_s: float
    on_s: float
    off_s: float

    def covers(self, t: float) -> bool:
        return self.start_s <= t < self.start_s + self.duration_s

    def wants_on(self, t: float) -> bool:
        return (t - self.start_s) % (self.on_s + self.off_s) < self.on_s


@dataclass(frozen=True)
class ControllerOutput:
    compressor_on: bool
    defrost_on: bool
    defrost_source: str | None  # "scheduled", "forced" or None


class Controller:
    def __init__(self, thermostat: ThermostatParams, defrost: DefrostParams) -> None:
        self.thermostat = thermostat
        self.defrost = defrost
        self.compressor_on = thermostat.initial_compressor_on
        # -inf: at t=0 the compressor is assumed to have been in its state long enough
        self._last_switch_s = -math.inf
        self._defrost_until: float | None = None
        self._defrost_source: str | None = None
        self._next_scheduled_s = defrost.first_offset_s if defrost.enabled else math.inf
        self._forced: list[ForcedDefrost] = []
        self._short_cycles: list[ShortCycle] = []
        self.fault_active: str | None = None
        self.switch_count = 0

    # ---- override hook (Part 2) --------------------------------------------------------
    def force_defrost(self, start_s: float, duration_s: float) -> None:
        """OVERRIDE HOOK, disabled unless called: request a forced defrost window."""
        if duration_s <= 0:
            raise ValueError("duration_s must be > 0")
        self._forced.append(ForcedDefrost(float(start_s), float(duration_s)))

    def force_short_cycle(self, start_s: float, duration_s: float, on_s: float, off_s: float) -> None:
        """FAULT OVERRIDE (Task 3.4), disabled unless called: short-cycling compressor in the window."""
        if duration_s <= 0 or on_s <= 0 or off_s <= 0:
            raise ValueError("duration_s, on_s and off_s must be > 0")
        self._short_cycles.append(ShortCycle(float(start_s), float(duration_s), float(on_s), float(off_s)))

    @property
    def overrides_active(self) -> bool:
        return bool(self._forced) or bool(self._short_cycles)

    # ---- internals ---------------------------------------------------------------------
    def _set_compressor(self, on: bool, t: float) -> None:
        if on != self.compressor_on:
            self.compressor_on = on
            self._last_switch_s = t
            self.switch_count += 1

    def _may_stop(self, t: float) -> bool:
        return not self.compressor_on or t - self._last_switch_s >= self.thermostat.min_on_s

    def _may_start(self, t: float) -> bool:
        return self.compressor_on or t - self._last_switch_s >= self.thermostat.min_off_s

    def _forced_window(self, t: float) -> ForcedDefrost | None:
        for w in self._forced:
            if w.covers(t):
                return w
        return None

    # ---- main --------------------------------------------------------------------------
    def update(self, t: float, measured_temperature_c: float) -> ControllerOutput:
        """Decide the actuator states for the interval [t, t + dt)."""
        self.fault_active = None
        # 1. end of an active defrost
        if self._defrost_until is not None and t >= self._defrost_until:
            self._defrost_until = None
            self._defrost_source = None

        # 2. start a defrost if one is due (scheduled or forced) and the compressor may stop
        if self._defrost_until is None:
            scheduled_due = t >= self._next_scheduled_s
            forced = self._forced_window(t)
            if (scheduled_due or forced is not None) and self._may_stop(t):
                ends: list[float] = []
                sources: list[str] = []
                if scheduled_due:
                    ends.append(t + self.defrost.duration_s)
                    sources.append("scheduled")
                    while self._next_scheduled_s <= t:  # next slot on the fixed grid
                        self._next_scheduled_s += self.defrost.interval_s
                if forced is not None:
                    ends.append(forced.end_s)
                    sources.append("forced")
                self._defrost_until = max(ends)
                self._defrost_source = "+".join(sources)
                self._set_compressor(False, t)

        # 3. a forced window may extend a defrost that is already running
        if self._defrost_until is not None:
            forced = self._forced_window(t)
            if forced is not None and forced.end_s > self._defrost_until:
                self._defrost_until = forced.end_s
                if self._defrost_source and "forced" not in self._defrost_source:
                    self._defrost_source += "+forced"
            return ControllerOutput(compressor_on=False, defrost_on=True, defrost_source=self._defrost_source)

        # 4a. fault override: short-cycling (thermostat and min ON/OFF protection bypassed)
        sc = next((w for w in self._short_cycles if w.covers(t)), None)
        if sc is not None:
            self.fault_active = "short_cycle"
            self._set_compressor(sc.wants_on(t), t)
            return ControllerOutput(compressor_on=self.compressor_on, defrost_on=False, defrost_source=None)

        # 4. hysteresis thermostat with compressor protection
        th = self.thermostat
        if self.compressor_on and measured_temperature_c < th.off_threshold_c and self._may_stop(t):
            self._set_compressor(False, t)
        elif not self.compressor_on and measured_temperature_c > th.on_threshold_c and self._may_start(t):
            self._set_compressor(True, t)
        return ControllerOutput(compressor_on=self.compressor_on, defrost_on=False, defrost_source=None)
