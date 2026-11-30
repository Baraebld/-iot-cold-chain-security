"""Attack 3: controller-state manipulation (Task 2.4, PROJECT_PLAN 2.4).

Scenario: a compromised controller, or the firmware/gateway that runs it, forces the appliance into
defrost (heater ON, compressor OFF) while its telemetry claims normal cooling. The compartment warms up;
the controller's own reports say everything is fine.

This is the ONLY attack that changes GROUND TRUTH:
* ACTUAL side: physical_overrides() returns a forced defrost for the attack window. The runner applies it
  through the model's documented override hook (Refrigerator.force_defrost). Like any defrost it obeys the
  compressor's minimum ON time, so the actual start can lag the window start by up to min_on_s. The actual
  interval is labelled in labels.csv (ground_truth_override), and metadata.json has
  "ground_truth_modified": true with the reason. The true temperature in ground_truth.csv rises because the
  heater really runs.
* REPORTED side (mode substitute, the manipulation sits in the device's reporting path):
  - controller telemetry (`report`):
      normal_cooling   compressor_reported = 1, defrost_reported = 0 for the whole window
      freeze           the last legitimate controller report before the window, repeated unchanged
  - energy telemetry (`energy`):
      honest           not touched: power_w shows the real heater power (305 W in this model), and
                       energy_wh_cumulative the real consumption
      falsified        power_w = the nominal power for the REPORTED compressor state
                       (compressor_power_w if compressor_reported = 1, else idle_power_w);
                       energy_wh_cumulative continues from the last legitimate value at that fake power.
                       After the window the device reports its real counter again, so the cumulative
                       value jumps by the hidden difference (a visible after-effect, documented).
  - primary temperature: NOT touched (one attack at a time). It honestly shows the rise.

The attacker controls the controller, so it knows the appliance's nominal powers. They are given as
params, not read from the simulator.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from pc.attacks.base import SUBSTITUTE, Attack, AttackContext, AttackSpec, PhysicalOverride

REPORTS = ("normal_cooling", "freeze")
ENERGY = ("honest", "falsified")
PARAMS = {"report", "energy", "compressor_power_w", "idle_power_w"}


def _power(params: Mapping[str, Any], key: str) -> float:
    v = params.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        raise ValueError(f"params.{key} must be a number >= 0 (W) when energy is falsified")
    return float(v)


class ControllerManipulation(Attack):
    type_name = "controller_manipulation"
    threat_scenario = (
        "A compromised refrigerator controller (or its firmware/gateway) forces the defrost heater on and the "
        "compressor off, so the compartment actually warms, while its controller telemetry claims normal cooling "
        "(or freezes the last normal report). Optionally the energy telemetry is falsified too, so the power "
        "reading matches the claimed compressor state. Only the primary temperature and physics consistency "
        "reveal it."
    )
    modifies_ground_truth = True
    ground_truth_reason = (
        "Controller-state manipulation physically changes the appliance: the compromised controller forces "
        "defrost (heater ON, compressor OFF) during the attack window. Applied via the model's force_defrost "
        "override hook; the true temperature therefore rises. All other attacks leave ground truth unchanged."
    )

    @classmethod
    def validate_params(cls, params: Mapping[str, Any]) -> None:
        unknown = set(params) - PARAMS
        if unknown:
            raise ValueError(f"unknown params {sorted(unknown)} (allowed: {sorted(PARAMS)})")
        if params.get("report") not in REPORTS:
            raise ValueError(f"params.report must be one of {REPORTS}")
        if params.get("energy") not in ENERGY:
            raise ValueError(f"params.energy must be one of {ENERGY}")
        if params["energy"] == "falsified":
            _power(params, "compressor_power_w")
            _power(params, "idle_power_w")
        elif {"compressor_power_w", "idle_power_w"} & set(params):
            raise ValueError("compressor_power_w / idle_power_w only apply to energy: falsified")

    def __init__(self, spec: AttackSpec) -> None:
        super().__init__(spec)
        p = spec.params
        self.report: str = p["report"]
        self.energy: str = p["energy"]
        if spec.mode != SUBSTITUTE:
            raise ValueError("controller_manipulation runs in mode substitute (the manipulation sits in the "
                             "device's own reporting path)")
        want = ("controller", "energy") if self.energy == "falsified" else ("controller",)
        if tuple(spec.target_topics) != want:
            raise ValueError(f"with energy: {self.energy}, target_topics must be {list(want)} "
                             "(primary temperature stays honest in this attack)")
        self.p_on = float(p.get("compressor_power_w", 0.0))
        self.p_idle = float(p.get("idle_power_w", 0.0))
        self._frozen: dict[str, int] = {}
        self._reported_compressor = 1
        self._fake_cum = 0.0
        self._dt = 0.0

    def physical_overrides(self, dt_s: float) -> list[PhysicalOverride]:
        # The model's state at step time t is the controller decision taken at t - dt (it describes the step
        # that just ended). Requesting the defrost from start - dt makes the ACTUAL forced state appear in
        # exactly the ground-truth rows whose reports are manipulated (t in [start, end)). Otherwise the first
        # honest report after the window would still show defrost_reported = 1.
        return [PhysicalOverride("forced_defrost", max(0.0, self.spec.start_offset_s - dt_s), self.spec.duration_s)]

    def describe(self) -> dict[str, Any]:
        d = super().describe()
        d["ground_truth_modified"] = True
        d["physical_override"] = {"kind": "forced_defrost", "start_s": self.spec.start_offset_s,
                                  "duration_s": self.spec.duration_s}
        return d

    def on_start(self, ctx: AttackContext) -> None:
        ctl = ctx.last_legit.get("controller")
        # the last legitimate report before the window; at t = 0 there is none: report normal cooling
        self._frozen = ({"compressor_reported": int(ctl["compressor_reported"]),
                         "defrost_reported": int(ctl["defrost_reported"])} if ctl
                        else {"compressor_reported": 1, "defrost_reported": 0})
        en = ctx.last_legit.get("energy")
        self._fake_cum = float(en["energy_wh_cumulative"]) if en else 0.0
        self._dt = ctx.dt_s

    @property
    def frozen_report(self) -> dict[str, int]:
        return dict(self._frozen)

    def substitute(self, ctx: AttackContext, topic_name: str, values: dict[str, Any]) -> dict[str, Any] | None:
        if topic_name == "controller":
            rep = ({"compressor_reported": 1, "defrost_reported": 0} if self.report == "normal_cooling"
                   else dict(self._frozen))
            self._reported_compressor = rep["compressor_reported"]
            return {**values, **rep}
        if topic_name == "energy":  # reported after controller in the same step (REPORTED_TOPICS order)
            power = self.p_on if self._reported_compressor else self.p_idle
            self._fake_cum += power * self._dt / 3600.0
            return {**values, "power_w": round(power, 2), "energy_wh_cumulative": round(self._fake_cum, 4)}
        return values
