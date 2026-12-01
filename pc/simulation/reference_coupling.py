"""Reference-coupled mode of the SIMULATED refrigerator (Task 3.2, controlled comparison procedure).

The PHYSICAL ESP8266 NodeMCU + DHT11 publishes the real temperature it measures (room air, or a sealed box in a
real fridge). In this mode the simulator's TRUE temperature is driven by that measurement instead of the thermal
model, so in normal operation the simulated primary sensor and the physical reference agree within a tolerance
(characterised in datasets/processed/reference_agreement.json). That makes a spoofed primary value detectable
against a real, independent measurement in the lab.

  true_temperature_c(t)     = moving average of the valid DHT11 readings received in the last window_s seconds
                              (smooths the DHT11's 1 C steps); held at the last value while the reference is stale
  measured_temperature_c(t) = true + the simulator's own Gaussian sensor noise (as in standalone mode)

The controller and energy meter keep running on the measured value exactly as in standalone mode. In room air
(~20-25 C) this means the simulated compressor stays ON the whole time; that is expected for this procedure,
whose only purpose is primary-vs-reference agreement.

Data separation (hard rule 7): the DHT11 readings used here are PHYSICAL and are logged by the runner to their own
file (reference_coupling.csv); ground_truth.csv keeps the simulator's TrueState only.

Pure Python, no MQTT: the subscriber (pc/simulation/reference_subscriber.py) feeds `ReferenceSmoother.add()`.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable

from pc.simulation.params import SimulationParams
from pc.simulation.refrigerator import Refrigerator


@dataclass(frozen=True, slots=True)
class ReferenceReading:
    received_monotonic_s: float
    receive_time: str           # UTC ISO-8601 Z (PC clock)
    temperature_c: float
    boot_id: str
    sequence: int
    timestamp: str | None       # ESP8266 timestamp (null until NTP synced)


@dataclass(frozen=True, slots=True)
class CouplingSample:
    """What the coupled step used: logged to reference_coupling.csv."""

    status: str                 # "coupled" / "stale" (no valid reading within max_age_s: value held)
    smoothed_c: float | None
    n_in_window: int
    latest: ReferenceReading | None
    latest_age_s: float | None


class ReferenceSmoother:
    """Thread-safe moving average over the valid DHT11 readings of the last `window_s` seconds."""

    def __init__(self, window_s: float = 60.0, max_age_s: float = 30.0,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        if window_s <= 0 or max_age_s <= 0:
            raise ValueError("window_s and max_age_s must be > 0")
        self.window_s, self.max_age_s = window_s, max_age_s
        self._now = monotonic
        self._buf: deque[ReferenceReading] = deque()
        self._lock = threading.Lock()
        self.received = 0
        self.rejected = 0

    def add(self, reading: ReferenceReading) -> None:
        with self._lock:
            self._buf.append(reading)
            self.received += 1

    def reject(self) -> None:
        with self._lock:
            self.rejected += 1

    def sample(self) -> CouplingSample:
        now = self._now()
        with self._lock:
            while self._buf and now - self._buf[0].received_monotonic_s > self.window_s:
                self._buf.popleft()
            latest = self._buf[-1] if self._buf else None
            age = None if latest is None else now - latest.received_monotonic_s
            if latest is None or age is None or age > self.max_age_s:
                return CouplingSample("stale", None, len(self._buf), latest, age)
            vals = [r.temperature_c for r in self._buf]
            return CouplingSample("coupled", sum(vals) / len(vals), len(vals), latest, age)


class ReferenceCoupledRefrigerator(Refrigerator):
    """Refrigerator whose TRUE temperature follows the smoothed physical reference (see module docstring)."""

    def __init__(self, params: SimulationParams, smoother: ReferenceSmoother, seed: int | None = None,
                 initial_temperature_c: float | None = None) -> None:
        super().__init__(params, seed)
        self.smoother = smoother
        self.last_sample: CouplingSample | None = None
        if initial_temperature_c is not None:
            self.true_temperature_c = initial_temperature_c
            self.measured_temperature_c = self.sensor.measure(self.true_temperature_c)

    def _next_true_temperature_c(self, compressor_on: bool, defrost_on: bool) -> float:
        s = self.smoother.sample()
        self.last_sample = s
        return self.true_temperature_c if s.smoothed_c is None else s.smoothed_c
