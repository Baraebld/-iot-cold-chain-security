"""Defense 3: energy consumption anomaly detection (Task 3.5, PROJECT_PLAN.md 3.4).

One isolated detector, `energy_monitor` (raspberry_pi/config/detection.yaml), per run_id, in SIMULATED time
(sim_time_s of the messages). Alert types:

  energy_telemetry_invalid  validation of the energy telemetry itself:
                              cumulative_decrease    energy_wh_cumulative went down within a run
                              integration_mismatch   dE != power_w * dt / 3600 between consecutive messages
                                                     (a sample describes the step (t - dt, t]); for a gap of several
                                                     steps dE must lie within [0, max_plausible_power_w * dt / 3600].
                                                     The evidence carries a unit hint when dE / (P dt) is ~3600
                                                     (J) or ~1000 (mWh), within 1 %
                              power_out_of_range     power_w < 0 or > max_plausible_power_w
  power_state_mismatch      measured power level of a step vs the level expected for the REPORTED compressor /
                            defrost state of the same step, k consecutive steps
  high_consumption          energy of the last 1 sim-hour above the normal maximum
  continuous_consumption    power above standby without interruption for longer than the normal maximum
                            (compressor or heater never stops)
  energy_accumulation       energy of the last 6 sim-hours or of the last sim-day above the normal maximum

Every alert carries the feature, its limit, and CORRELATED EVIDENCE: the current reported controller state, the
last controller transitions (sim time, compressor / defrost) and the primary temperature now / 1 h ago / min / max
over the last hour. A kind re-alerts at most once per realert_sim_s per run. Bounded state (MAX_RUNS runs, ~25 h
of samples each).
"""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Iterable
from typing import Any

from raspberry_pi.alerts.schema import AlertDraft
from raspberry_pi.detection.base import Detector
from raspberry_pi.mqtt.ingestion import IngestedMessage

MAX_RUNS = 200
# a step in kWh (0.0003 per 10 s) is destroyed by 4-decimal rounding, so kWh telemetry is detected (ratio ~0) but
# not labelled; mWh and J keep their exact ratio
UNIT_HINTS = ((1000.0, "mWh reported as Wh?"), (3600.0, "J reported as Wh?"))


class _Run:
    def __init__(self, keep_s: float) -> None:
        self.keep_s = keep_s
        self.last: tuple[float, float, float] | None = None      # (t, cumulative Wh, power W)
        self.energy: OrderedDict[float, float] = OrderedDict()    # sim t -> cumulative Wh (last keep_s)
        self.active_since: float | None = None
        self.ctrl: dict[float, tuple[int, int]] = {}               # sim t -> reported (comp, defrost), for the join
        self.power: dict[float, float] = {}
        self.state: tuple[int, int] | None = None
        self.transitions: deque[dict[str, Any]] = deque(maxlen=6)
        self.temps: deque[tuple[float, float]] = deque()
        self.mismatch_run = 0
        self.last_alert: dict[str, float] = {}
        self.suppressed: dict[str, int] = {}


class EnergyMonitorDetector(Detector):
    name = "energy_monitor"
    version = "1"
    message_types = ("energy", "controller", "primary")

    def __init__(self, window_1h_max_wh: float, window_6h_max_wh: float, window_24h_max_wh: float,
                 continuous_max_s: float, standby_power_w: float = 5.0, compressor_power_w: float = 100.0,
                 heater_power_w: float = 300.0, power_tolerance_w: float = 25.0, power_k: int = 2,
                 active_power_w: float = 30.0, max_plausible_power_w: float = 1000.0,
                 integration_abs_tol_wh: float = 0.0005, integration_rel_tol: float = 0.01,
                 realert_sim_s: float = 3600.0, dt_s: float = 10.0, baseline_source: str | None = None) -> None:
        if min(window_1h_max_wh, window_6h_max_wh, window_24h_max_wh, continuous_max_s, power_tolerance_w,
               max_plausible_power_w, dt_s) <= 0 or not 1 <= power_k <= 10:
            raise ValueError("limits must be > 0 and 1 <= power_k <= 10")
        if not window_1h_max_wh < window_6h_max_wh < window_24h_max_wh:
            raise ValueError("window limits must grow with the window")
        super().__init__(window_1h_max_wh=window_1h_max_wh, window_6h_max_wh=window_6h_max_wh,
                         window_24h_max_wh=window_24h_max_wh, continuous_max_s=continuous_max_s,
                         standby_power_w=standby_power_w, compressor_power_w=compressor_power_w,
                         heater_power_w=heater_power_w, power_tolerance_w=power_tolerance_w, power_k=power_k,
                         active_power_w=active_power_w, max_plausible_power_w=max_plausible_power_w,
                         integration_abs_tol_wh=integration_abs_tol_wh, integration_rel_tol=integration_rel_tol,
                         realert_sim_s=realert_sim_s, dt_s=dt_s, baseline_source=baseline_source)
        self.p = dict(self.params)
        self.dt = dt_s
        self.windows = ((3600.0, window_1h_max_wh, "high_consumption"),
                        (6 * 3600.0, window_6h_max_wh, "energy_accumulation"),
                        (24 * 3600.0, window_24h_max_wh, "energy_accumulation"))
        self.runs: OrderedDict[str, _Run] = OrderedDict()

    # ------------------------------------------------------------------------------------------------ helpers
    def expected_power(self, comp: int, dfr: int) -> float:
        return self.p["standby_power_w"] + comp * self.p["compressor_power_w"] + dfr * self.p["heater_power_w"]

    def _run(self, rid: str) -> _Run:
        r = self.runs.get(rid)
        if r is None:
            r = self.runs[rid] = _Run(24 * 3600.0 + 2 * self.dt)
            if len(self.runs) > MAX_RUNS:
                self.runs.popitem(last=False)
        self.runs.move_to_end(rid)
        return r

    def _context(self, run: _Run, t: float) -> dict[str, Any]:
        """Correlated evidence: controller state/transitions and the temperature over the last hour."""
        temps = [(s, v) for s, v in run.temps if t - s <= 3600.0]
        ctx: dict[str, Any] = {
            "reported_state": None if run.state is None else {"compressor": run.state[0], "defrost": run.state[1]},
            "recent_controller_transitions": list(run.transitions),
        }
        if temps:
            vals = [v for _, v in temps]
            ctx["temperature_last_hour_c"] = {"now": temps[-1][1], "first": temps[0][1],
                                              "first_sim_time_s": temps[0][0], "min": min(vals), "max": max(vals)}
        return ctx

    def _alert(self, run: _Run, msg: IngestedMessage, t: float, type_: str, kind: str, severity: str, reason: str,
               ev: dict[str, Any], key: str | None = None) -> list[AlertDraft]:
        key = key or f"{type_}/{kind}"
        last = run.last_alert.get(key)
        if last is not None and t - last < self.p["realert_sim_s"]:
            run.suppressed[key] = run.suppressed.get(key, 0) + 1
            return []
        run.last_alert[key] = t
        evidence = {"kind": kind, "sim_time_s": t, **ev, "context": self._context(run, t),
                    "suppressed_since_last_alert": run.suppressed.pop(key, 0)}
        return [AlertDraft(type=type_, severity=severity, reason=reason, run_id=msg.run_id,
                           timestamp=msg.receive_time, evidence=evidence, triggering_messages=(msg.ref(),),
                           sim_time_s=t)]

    # ------------------------------------------------------------------------------------------------ main
    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        p, t, rid = msg.payload, msg.sim_time_s, msg.run_id
        if not msg.valid or p is None or t is None or rid is None:
            return []
        run = self._run(rid)
        if msg.message_type == "primary":
            if not run.temps or t > run.temps[-1][0]:
                run.temps.append((t, float(p["temperature_c"])))
                while run.temps and t - run.temps[0][0] > 3600.0 + self.dt:
                    run.temps.popleft()
            return []
        if msg.message_type == "controller":
            st = (int(p["compressor_reported"]), int(p["defrost_reported"]))
            if run.state is not None and st != run.state:
                run.transitions.append({"sim_time_s": t, "compressor": st[0], "defrost": st[1]})
            run.state = st
            run.ctrl[t] = st
            return self._join(run, msg, t)
        return self._energy(run, msg, t, float(p["power_w"]), float(p["energy_wh_cumulative"]))

    def _energy(self, run: _Run, msg: IngestedMessage, t: float, pw: float, e: float) -> list[AlertDraft]:
        out: list[AlertDraft] = []
        if run.last is not None and t <= run.last[0]:
            return []   # replayed / out-of-order sample: not a new observation
        # ---- 1. telemetry validation
        if pw < 0 or pw > self.p["max_plausible_power_w"]:
            out += self._alert(run, msg, t, "energy_telemetry_invalid", "power_out_of_range", "medium",
                               f"power_w {pw:g} W outside 0..{self.p['max_plausible_power_w']:g} W",
                               {"power_w": pw, "max_plausible_power_w": self.p["max_plausible_power_w"]})
        if run.last is not None:
            t0, e0, _ = run.last
            d_t, d_e = t - t0, e - e0
            if d_e < -self.p["integration_abs_tol_wh"]:
                out += self._alert(run, msg, t, "energy_telemetry_invalid", "cumulative_decrease", "high",
                                   f"cumulative energy decreased {e0:g} -> {e:g} Wh within run",
                                   {"previous_wh": e0, "current_wh": e, "previous_sim_time_s": t0})
            elif abs(d_t - self.dt) < 1e-6:
                exp = pw * d_t / 3600.0
                tol = self.p["integration_abs_tol_wh"] + self.p["integration_rel_tol"] * exp
                if abs(d_e - exp) > tol:
                    ratio = d_e / exp if exp > 0 else None
                    hint = next((h for r, h in UNIT_HINTS if ratio and abs(ratio / r - 1) < 0.01), None)
                    out += self._alert(run, msg, t, "energy_telemetry_invalid", "integration_mismatch", "high",
                                       f"energy step {d_e:.4f} Wh but power {pw:g} W x {d_t:g} s = {exp:.4f} Wh"
                                       + (f" ({hint})" if hint else ""),
                                       {"delta_energy_wh": round(d_e, 6), "expected_wh": round(exp, 6),
                                        "tolerance_wh": round(tol, 6), "power_w": pw, "dt_s": d_t,
                                        "ratio": None if ratio is None else round(ratio, 4), "unit_hint": hint})
            elif d_t > self.dt:   # messages missing: only bounds can be checked
                hi = self.p["max_plausible_power_w"] * d_t / 3600.0
                if d_e > hi + self.p["integration_abs_tol_wh"]:
                    out += self._alert(run, msg, t, "energy_telemetry_invalid", "integration_mismatch", "high",
                                       f"energy rose {d_e:.4f} Wh over a {d_t:g} s gap, more than "
                                       f"{self.p['max_plausible_power_w']:g} W could deliver ({hi:.4f} Wh)",
                                       {"delta_energy_wh": round(d_e, 6), "max_wh": round(hi, 6), "dt_s": d_t,
                                        "gap": True})
        run.last = (t, e, pw)
        run.energy[t] = e
        while run.energy and t - next(iter(run.energy)) > run.keep_s:
            run.energy.popitem(last=False)
        # ---- 2. rolling-window energy
        for w, limit, typ in self.windows:
            e_then = run.energy.get(round(t - w, 6))
            if e_then is None:
                continue   # window not complete (run younger than w, or the sample w ago is missing)
            used = e - e_then
            if used > limit:
                label = f"{w / 3600:g} h"
                out += self._alert(run, msg, t, typ, f"window_{w / 3600:g}h", "medium" if w > 3600 else "high",
                                   f"{used:.1f} Wh in the last {label} (normal max {limit:g} Wh)",
                                   {"window_s": w, "energy_wh": round(used, 4), "limit_wh": limit,
                                    "mean_power_w": round(used * 3600.0 / w, 2)})
        # ---- 3. continuous consumption
        if pw > self.p["active_power_w"]:
            if run.active_since is None:
                run.active_since = t - self.dt
            dur = t - run.active_since
            if dur > self.p["continuous_max_s"]:
                out += self._alert(run, msg, t, "continuous_consumption", "sustained_power", "high",
                                   f"power above {self.p['active_power_w']:g} W without a break for {dur / 60:.0f} "
                                   f"sim-min (normal max {self.p['continuous_max_s'] / 60:.0f} min)",
                                   {"active_s": dur, "limit_s": self.p["continuous_max_s"], "power_w": pw,
                                    "active_since_sim_s": run.active_since})
        else:
            run.active_since = None
        run.power[t] = pw
        return out + self._join(run, msg, t)

    def _join(self, run: _Run, msg: IngestedMessage, t: float) -> list[AlertDraft]:
        """power_state_mismatch once both the controller and the energy message of step t are in."""
        if t not in run.ctrl or t not in run.power:
            for d in (run.ctrl, run.power):
                while len(d) > 50:
                    d.pop(next(iter(d)))
            return []
        comp, dfr = run.ctrl.pop(t)
        pw = run.power.pop(t)
        exp = self.expected_power(comp, dfr)
        if abs(pw - exp) <= self.p["power_tolerance_w"]:
            run.mismatch_run = 0
            return []
        run.mismatch_run += 1
        if run.mismatch_run < self.p["power_k"]:
            return []
        levels = {"standby": self.expected_power(0, 0), "compressor": self.expected_power(1, 0),
                  "heater": self.expected_power(0, 1), "compressor+heater": self.expected_power(1, 1)}
        near = min(levels, key=lambda k: abs(levels[k] - pw))
        measured = near if abs(levels[near] - pw) <= self.p["power_tolerance_w"] else "unknown"
        return self._alert(run, msg, t, "power_state_mismatch", f"measured_{measured}", "high",
                           f"power {pw:g} W ({measured} level) but reported compressor={comp} defrost={dfr} "
                           f"implies {exp:g} W", {"power_w": pw, "expected_power_w": exp, "measured_level": measured,
                                                  "reported_compressor": comp, "reported_defrost": dfr,
                                                  "tolerance_w": self.p["power_tolerance_w"],
                                                  "consecutive_steps": run.mismatch_run})
