"""Attack interface for Part 2 (Task 2.1). Attacks live here, never in pc/simulation/.

Threat model (docs/threat_model.md): the attacker holds a leaked/compromised MQTT credential
with the same rights as the simulator. In the lab that is the broker account `attacker`.

Two injection modes, chosen per experiment (docs/attack_framework.md):

* INJECT ("inject"): the attacker publishes its OWN messages, as MQTT user `attacker`, in
  PARALLEL with the legitimate simulator, which keeps publishing unchanged. Per step, while
  active, the runner calls `inject(ctx)` and publishes whatever it returns.
* SUBSTITUTE ("substitute"), a simulated man-in-the-middle: while active, the simulator's
  reporting layer hands the target topics' values to `substitute(...)` instead of sending them.
  What it returns is sent on the simulator's own connection (sequence numbers continue); None
  drops the message (its sequence number is still used up). The TrueState is never touched,
  and the attack sees only reported values.

Window: the runner calls start()/stop() at simulated times. The attack is active for a step
whose sim_time_s t satisfies start_offset_s <= t < start_offset_s + duration_s.
Only ONE attack may be active at a time (enforced here, process-wide).
"""

from __future__ import annotations

import threading
from abc import ABC
from dataclasses import dataclass, field
from typing import Any, ClassVar, Mapping

import numpy as np

INJECT, SUBSTITUTE = "inject", "substitute"
MODES = (INJECT, SUBSTITUTE)
ATTACKER_MQTT_ROLE = "attacker"


@dataclass(frozen=True)
class AttackSpec:
    """The `attack:` section of an experiment YAML."""

    type: str
    mode: str
    start_offset_s: float
    duration_s: float
    target_topics: tuple[str, ...]
    params: Mapping[str, Any] = field(default_factory=dict)
    expected_effect: str = ""

    @property
    def end_offset_s(self) -> float:
        return self.start_offset_s + self.duration_s

    def in_window(self, sim_time_s: float) -> bool:
        return self.start_offset_s <= sim_time_s < self.end_offset_s


OVERRIDE_KINDS = ("forced_defrost",)


@dataclass(frozen=True)
class PhysicalOverride:
    """A change to the SIMULATED appliance's actual behaviour, applied via the model's override hook."""

    kind: str            # "forced_defrost": heater ON, compressor OFF (Refrigerator.force_defrost)
    start_s: float
    duration_s: float

    def __post_init__(self) -> None:
        if self.kind not in OVERRIDE_KINDS:
            raise ValueError(f"unknown override kind {self.kind!r} (known: {OVERRIDE_KINDS})")
        if self.duration_s <= 0 or self.start_s < 0:
            raise ValueError("override needs start_s >= 0 and duration_s > 0")


@dataclass
class AttackContext:
    """What an attack may know or use. It never includes the simulator's TrueState."""

    experiment_id: str
    device_id: str          # the identity the legitimate device uses (an attacker can copy it)
    topics: Mapping[str, str]
    dt_s: float
    rng: np.random.Generator
    sim_time_s: float = 0.0
    # latest legitimate payload per topic as it went over the wire (an attacker with the
    # credential cannot subscribe, but a MITM sees them; inject attacks use it only if their
    # threat scenario allows)
    last_legit: dict[str, dict[str, Any]] = field(default_factory=dict)
    run_id: str = ""        # run_id the legitimate device puts in its payloads


@dataclass(frozen=True)
class InjectedMessage:
    """One message the attacker publishes (inject mode). `payload` is sent exactly as given."""

    topic_name: str
    payload: dict[str, Any]


class OneAttackOnly(RuntimeError):
    pass


_active_lock = threading.Lock()
_active: "Attack | None" = None


class Attack(ABC):
    """Base class. Subclasses set the class attributes and override the hooks they need."""

    type_name: ClassVar[str]
    threat_scenario: ClassVar[str]
    supported_modes: ClassVar[tuple[str, ...]] = MODES

    def __init__(self, spec: AttackSpec) -> None:
        if spec.mode not in self.supported_modes:
            raise ValueError(f"{self.type_name} does not support mode {spec.mode!r} (supported: {self.supported_modes})")
        self.validate_params(spec.params)
        self.spec = spec
        self._active = False

    # ---- lifecycle (called by the runner) ----------------------------------------------
    def start(self, ctx: AttackContext) -> None:
        global _active
        with _active_lock:
            if _active is not None:
                raise OneAttackOnly(f"cannot start {self.type_name}: {_active.type_name} is already active "
                                    "(only one attack per experiment)")
            _active = self
            self._active = True
        self.on_start(ctx)

    def stop(self, ctx: AttackContext) -> None:
        global _active
        if not self._active:
            return
        try:
            self.on_stop(ctx)
        finally:
            with _active_lock:
                self._active = False
                if _active is self:
                    _active = None

    def is_active(self) -> bool:
        return self._active

    # ---- physical side (ground truth) ---------------------------------------------------
    # Almost every attack only changes what is REPORTED. An attack that changes what ACTUALLY happens in
    # the appliance (Task 2.4: a manipulated controller forcing the heater on) must set
    # modifies_ground_truth = True and explain why in ground_truth_reason. The runner applies the
    # overrides through the model's documented override hook and marks metadata.json with
    # "ground_truth_modified": true. Overrides from any other attack are refused.
    modifies_ground_truth: bool = False
    ground_truth_reason: str = ""

    def physical_overrides(self, dt_s: float) -> list["PhysicalOverride"]:
        return []

    def describe(self) -> dict[str, Any]:
        s = self.spec
        return {"type": self.type_name, "threat_scenario": self.threat_scenario, "mode": s.mode,
                "start_offset_s": s.start_offset_s, "duration_s": s.duration_s, "end_offset_s": s.end_offset_s,
                "target_topics": list(s.target_topics), "params": dict(s.params), "expected_effect": s.expected_effect,
                "mqtt_user": ATTACKER_MQTT_ROLE if s.mode == INJECT else "simulator (MITM on its connection)"}

    # ---- hooks for subclasses ------------------------------------------------------------
    @classmethod
    def validate_params(cls, params: Mapping[str, Any]) -> None:
        """Raise ValueError for invalid params. The default accepts none."""
        if params:
            raise ValueError(f"{cls.type_name} takes no params, got {sorted(params)}")

    def on_start(self, ctx: AttackContext) -> None:
        pass

    def on_stop(self, ctx: AttackContext) -> None:
        pass

    def inject(self, ctx: AttackContext) -> list[InjectedMessage]:
        """INJECT mode: messages to publish as `attacker` in this step (called while active)."""
        return []

    def substitute(self, ctx: AttackContext, topic_name: str, values: dict[str, Any]) -> dict[str, Any] | None:
        """SUBSTITUTE mode: values to send instead of the device's, or None to drop."""
        return values


def active_attack() -> Attack | None:
    return _active
