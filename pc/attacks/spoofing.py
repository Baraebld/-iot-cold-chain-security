"""Attack 1: temperature spoofing / false data injection (Task 2.2, PROJECT_PLAN 2.2).

Target: lab/fridge01/sensors/primary only. Every spoofed message is schema-valid: same fields,
types and units as the device's. Only the value is false.

Variants (`params.variant`):
* constant: report `value_c`, e.g. 4.0 °C "everything is fine" while the true temperature rises,
  or an obviously abnormal value such as -20 or 40 °C. Optional `noise_std_c` adds sensor-like
  Gaussian noise (the attack's own seeded RNG), so the fake doesn't look like a stuck value.
* offset: report the device's reading + `offset_c`, e.g. -3 K.
* drift: report the device's reading + `offset_c` + `drift_c_per_h` x (hours since attack start),
  a slow drift that is harder to spot than a jump.

Modes:
* inject (leaked credential, MQTT user `attacker`): only `constant` is allowed. Under the ACL the
  attacker cannot subscribe, so it never sees the current reading, and offset/drift would need it.
* substitute (simulated MITM): all variants. The MITM sees the device's message and rewrites
  `temperature_c` only. Envelope, device_id and sequence stay the device's.

Identity fields in INJECT mode (the attacker builds the whole message). Assumption: it has seen at
least one legitimate message before, e.g. from the leaked device config or an earlier capture. So it
knows the format, the publish interval, the device_id and the run_id.
* device_id: `params.device_id`, default "copy" = the legitimate device's id. This is the
  realistic choice, because a foreign id is rejected by the Pi's known-device check. A literal
  string sends that id instead.
* run_id: copied from the legitimate messages.
* sequence (`params.sequence`):
  - "naive": the attacker's own counter, starting at 1 at attack start. It restarts far below
    the device's counter, so the receiver sees sequence numbers jump backwards.
  - "smart": continues the legitimate counter. In each step it reuses the sequence number the
    device has just sent, so no gap and no jump appear. Every number then arrives twice with
    different values. This is the attacker's best case: it knows the counter exactly (in the
    lab it is read from the legitimate stream, a stand-in for estimating it from one captured
    message plus the fixed interval).
* timestamp: the attacker's wall clock at publish. sim_time_s: the current simulated time
  (the device's value for that step).
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from pc.attacks.base import INJECT, SUBSTITUTE, Attack, AttackContext, AttackSpec, InjectedMessage
from shared.timeutil import utc_now_iso

VARIANTS = ("constant", "offset", "drift")
SEQUENCE_STRATEGIES = ("naive", "smart")
PARAMS = {"variant", "value_c", "offset_c", "drift_c_per_h", "noise_std_c", "sequence", "device_id"}
TOPIC = "primary"


def _finite(params: Mapping[str, Any], key: str) -> float:
    v = params.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"params.{key} must be a finite number")
    return float(v)


class TemperatureSpoofing(Attack):
    type_name = "temperature_spoofing"
    threat_scenario = (
        "An attacker with the leaked device credential (inject), or on the path between device and broker "
        "(substitute, simulated MITM), sends false primary temperature readings. The monitoring system then "
        "believes the compartment is fine (or alarming) while the true temperature is different. A plausible "
        "constant can hide a real temperature excursion, e.g. a failed or stuck defrost heater, from the "
        "cold-chain monitor. An absurd value tests whether the receiver rejects or flags impossible data."
    )

    @classmethod
    def validate_params(cls, params: Mapping[str, Any]) -> None:
        unknown = set(params) - PARAMS
        if unknown:
            raise ValueError(f"unknown params {sorted(unknown)} (allowed: {sorted(PARAMS)})")
        variant = params.get("variant")
        if variant not in VARIANTS:
            raise ValueError(f"params.variant must be one of {VARIANTS}")
        if variant == "constant":
            _finite(params, "value_c")
        else:
            if variant == "offset" or "offset_c" in params:  # drift: offset_c optional (default 0)
                _finite(params, "offset_c")
            if variant == "drift":
                _finite(params, "drift_c_per_h")
        if "noise_std_c" in params and _finite(params, "noise_std_c") < 0:
            raise ValueError("params.noise_std_c must be >= 0")
        if params.get("sequence", "smart") not in SEQUENCE_STRATEGIES:
            raise ValueError(f"params.sequence must be one of {SEQUENCE_STRATEGIES}")
        dev = params.get("device_id", "copy")
        if not isinstance(dev, str) or not dev:
            raise ValueError("params.device_id must be 'copy' or a device id string")

    def __init__(self, spec: AttackSpec) -> None:
        super().__init__(spec)
        p = spec.params
        if tuple(spec.target_topics) != (TOPIC,):
            raise ValueError("temperature_spoofing targets exactly [primary]")
        if spec.mode == INJECT and p["variant"] != "constant":
            raise ValueError(f"variant {p['variant']!r} needs the current reading; in inject mode the attacker cannot "
                             "subscribe (ACL), so only 'constant' is meaningful. Use mode substitute.")
        if spec.mode == SUBSTITUTE and ({"sequence", "device_id"} & set(p)):
            raise ValueError("sequence/device_id apply only to inject mode (in substitute mode the device's envelope "
                             "is kept)")
        self.variant: str = p["variant"]
        self.value_c = float(p.get("value_c", 0.0))
        self.offset_c = float(p.get("offset_c", 0.0))
        self.drift_c_per_h = float(p.get("drift_c_per_h", 0.0))
        self.noise_std_c = float(p.get("noise_std_c", 0.0))
        self.sequence: str = p.get("sequence", "smart")
        self.device_id: str = p.get("device_id", "copy")
        self._t0 = 0.0
        self._own_seq = 0

    def on_start(self, ctx: AttackContext) -> None:
        self._t0 = ctx.sim_time_s
        self._own_seq = 0

    def spoofed_value(self, ctx: AttackContext, reading_c: float | None) -> float:
        if self.variant == "constant":
            v = self.value_c
        else:
            assert reading_c is not None
            v = reading_c + self.offset_c
            if self.variant == "drift":
                v += self.drift_c_per_h * (ctx.sim_time_s - self._t0) / 3600.0
        if self.noise_std_c > 0:
            v += float(ctx.rng.normal(0.0, self.noise_std_c))
        return round(v, 3)  # the device's reporting resolution

    def substitute(self, ctx: AttackContext, topic_name: str, values: dict[str, Any]) -> dict[str, Any] | None:
        return {**values, "temperature_c": self.spoofed_value(ctx, values["temperature_c"])}

    def inject(self, ctx: AttackContext) -> list[InjectedMessage]:
        legit = ctx.last_legit.get(TOPIC)
        if self.sequence == "smart":
            if legit is None:
                return []  # nothing seen yet to continue from
            seq = int(legit["sequence"])
        else:
            self._own_seq += 1
            seq = self._own_seq
        payload = {
            "device_id": ctx.device_id if self.device_id == "copy" else self.device_id,
            "run_id": ctx.run_id,
            "sequence": seq,
            "timestamp": utc_now_iso(),
            "sim_time_s": ctx.sim_time_s,
            "temperature_c": self.spoofed_value(ctx, None),
        }
        return [InjectedMessage(TOPIC, payload)]
