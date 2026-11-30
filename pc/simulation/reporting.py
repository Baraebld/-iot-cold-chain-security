"""Reporting layer: turns the simulator's TRUE state into the values REPORTED over MQTT.

The model (refrigerator.py) produces ground truth (TrueState). This layer decides what
the device *claims*. In Part 1 it is the identity mapping: it reports exactly what the
simulated sensor/controller/meter see. Part 2 plugs manipulation in HERE, by wrapping
or replacing a Reporter, and never by modifying the TrueState (rule: ground truth and
reported values are never merged).

Mapping (identity):
    primary    temperature_c        <- measured_temperature_c  (sensor reading, incl. noise)
    controller compressor_reported  <- compressor_actual
               defrost_reported     <- defrost_actual
    energy     power_w              <- power_w
               energy_wh_cumulative <- energy_wh_cumulative
Rounding is the reporting resolution of a real device: temperature 0.001 degC, power 0.01 W,
energy 0.0001 Wh. It is applied only to reported values. Ground truth keeps full precision.

Message envelope fields (device_id, run_id, sequence, timestamp, sim_time_s) are added
by the publisher, not here.
"""

from __future__ import annotations

from typing import Any, Protocol

from pc.simulation.refrigerator import TrueState

# Topic names as in shared/config/default.yaml "topics"
PRIMARY, CONTROLLER, ENERGY = "primary", "controller", "energy"
REPORTED_TOPICS = (PRIMARY, CONTROLLER, ENERGY)


class Reporter(Protocol):
    def report(self, state: TrueState) -> dict[str, dict[str, Any] | None]:
        """Return {topic name: reported values} for one step.

        Omitting a topic = the device sends nothing (no sequence number used).
        A value of None = the device sent a message but it was lost in transit (its
        sequence number is used up, so the receiver sees a gap). Only an interceptor produces None.
        """
        ...


class IdentityReporter:
    """Part 1 reporter: reported values == simulated sensor/controller/meter values."""

    name = "identity"

    def report(self, state: TrueState) -> dict[str, dict[str, Any]]:
        return {
            PRIMARY: {"temperature_c": round(state.measured_temperature_c, 3)},
            CONTROLLER: {
                "compressor_reported": int(state.compressor_actual),
                "defrost_reported": int(state.defrost_actual),
            },
            ENERGY: {
                "power_w": round(state.power_w, 2),
                "energy_wh_cumulative": round(state.energy_wh_cumulative, 4),
            },
        }


class Interceptor(Protocol):
    """Something on the path between the device and the broker (Part 2 "substitute" mode).

    It sees only the REPORTED values of a topic, never the TrueState: a man-in-the-middle can
    read and rewrite messages, but not the physical state of the appliance.
    """

    def intercepts(self, topic_name: str, sim_time_s: float) -> bool: ...

    def intercept(self, topic_name: str, sim_time_s: float, values: dict[str, Any]) -> dict[str, Any] | None:
        """Return the values to send instead, or None to drop the message."""
        ...


class InterceptingReporter:
    """Wraps a Reporter. For intercepted topics the output is handed to the interceptor
    instead of being sent. The TrueState is never modified or exposed.

    After each report(): `intercepted` = topic names handed over in that step, and
    `originals` = the values the device produced before interception (kept locally for labels).
    """

    def __init__(self, base: Reporter, interceptor: Interceptor | None = None) -> None:
        self.base = base
        self.interceptor = interceptor
        self.name = getattr(base, "name", type(base).__name__)
        self.intercepted: set[str] = set()
        self.originals: dict[str, dict[str, Any]] = {}

    def report(self, state: TrueState) -> dict[str, dict[str, Any] | None]:
        out = self.base.report(state)
        self.intercepted, self.originals = set(), {}
        if self.interceptor is None:
            return out
        for name, values in list(out.items()):
            if values is not None and self.interceptor.intercepts(name, state.sim_time_s):
                self.intercepted.add(name)
                self.originals[name] = dict(values)
                out[name] = self.interceptor.intercept(name, state.sim_time_s, dict(values))
        return out
