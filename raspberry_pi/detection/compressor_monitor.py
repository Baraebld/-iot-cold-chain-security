"""Defense 2: compressor and controller-state monitoring (Task 3.4, PROJECT_PLAN.md 3.3).

Two isolated detectors (entries in raspberry_pi/config/detection.yaml):

  cycle_monitor      cycle_anomaly       features of the REPORTED controller telemetry, per run_id:
                                         ON / OFF segment durations, switches per sim-hour, defrost duration and the
                                         interval between defrost starts, compared with the normal envelope of the
                                         development baselines (datasets/processed/baseline_stats.json).
                                         kinds: on_too_short, off_too_short, on_too_long, off_too_long (both also while
                                         the segment is still running), excessive_switching, defrost_too_short,
                                         defrost_too_long (also while running), defrost_too_frequent, defrost_overdue
  state_consistency  state_consistency   physics checks across topics, per run_id:
                                         on_but_rising / off_but_falling: least-squares slope of the primary temperature
                                           over window_s while the reported state was constant the whole window
                                         defrost_like_rise_unreported: rising at defrost-like rates while
                                           defrost_reported = 0
                                         power_mismatch / heater_power_unreported: power of a step vs the power
                                           expected for the reported compressor/defrost state of the same step

Time base: SIMULATED time (sim_time_s of the simulator's messages), so results are deterministic and independent of
the speedup. A controller sample at sim_time t describes the step (t - dt, t] (dt = 10 s), as in Part 1.
Every alert carries the features and evidence. At most one alert per (run, kind) per realert_sim_s while a
condition lasts. Bounded state (MAX_RUNS runs).
"""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Iterable
from typing import Any

from raspberry_pi.alerts.schema import AlertDraft
from raspberry_pi.detection.base import Detector
from raspberry_pi.mqtt.ingestion import IngestedMessage

MAX_RUNS = 200


def _draft(msg: IngestedMessage, type_: str, severity: str, reason: str, evidence: dict[str, Any]) -> AlertDraft:
    return AlertDraft(type=type_, severity=severity, reason=reason, run_id=msg.run_id, timestamp=msg.receive_time,
                      evidence=evidence, triggering_messages=(msg.ref(),), sim_time_s=msg.sim_time_s)


class _Realert:
    def __init__(self, every_s: float) -> None:
        self.every = every_s
        self.last: dict[str, float] = {}
        self.suppressed: dict[str, int] = {}

    def allow(self, kind: str, t: float) -> tuple[bool, int]:
        last = self.last.get(kind)
        if last is not None and t - last < self.every:
            self.suppressed[kind] = self.suppressed.get(kind, 0) + 1
            return False, 0
        self.last[kind] = t
        return True, self.suppressed.pop(kind, 0)


# ------------------------------------------------------------------------------------------------ cycle monitor
class _CycleRun:
    def __init__(self, t: float, comp: int, defrost: int, realert: float) -> None:
        self.state = (comp, defrost)
        self.seg_start = t            # sim time where the current segment started (end of the previous one)
        self.first_segment = True     # censored: began before we saw the run
        self.last_t = t
        self.switches: deque[float] = deque()    # compressor transition times (last hour)
        self.prev_off_had_defrost = False
        self.off_had_defrost = defrost == 1
        self.defrost_start: float | None = t if defrost else None
        self.defrost_first = defrost == 1        # first defrost segment is censored too
        self.last_defrost_start: float | None = None
        self.rl = _Realert(realert)


class CycleMonitorDetector(Detector):
    name = "cycle_monitor"
    version = "1"
    message_types = ("controller",)

    def __init__(self, on_min_s: float, off_min_s: float, on_max_s: float, off_max_s: float,
                 switches_per_hour_max: float, defrost_min_s: float, defrost_max_s: float,
                 defrost_interval_min_s: float, defrost_interval_max_s: float, realert_sim_s: float = 3600.0,
                 baseline_source: str | None = None, dt_s: float = 10.0) -> None:
        vals = [on_min_s, off_min_s, on_max_s, off_max_s, switches_per_hour_max, defrost_min_s, defrost_max_s,
                defrost_interval_min_s, defrost_interval_max_s]
        if any(v <= 0 for v in vals) or on_min_s >= on_max_s or off_min_s >= off_max_s or defrost_min_s >= defrost_max_s:
            raise ValueError("cycle bounds must be > 0 and min < max")
        super().__init__(on_min_s=on_min_s, off_min_s=off_min_s, on_max_s=on_max_s, off_max_s=off_max_s,
                         switches_per_hour_max=switches_per_hour_max, defrost_min_s=defrost_min_s,
                         defrost_max_s=defrost_max_s, defrost_interval_min_s=defrost_interval_min_s,
                         defrost_interval_max_s=defrost_interval_max_s, realert_sim_s=realert_sim_s,
                         baseline_source=baseline_source, dt_s=dt_s)
        self.p = dict(self.params)
        self.dt = dt_s
        self.runs: OrderedDict[str, _CycleRun] = OrderedDict()

    def _alert(self, run: _CycleRun, msg: IngestedMessage, t: float, kind: str, severity: str, reason: str,
               ev: dict[str, Any]) -> list[AlertDraft]:
        ok, supp = run.rl.allow(kind, t)
        if not ok:
            return []
        return [_draft(msg, "cycle_anomaly", severity, reason,
                       {"kind": kind, "sim_time_s": t, **ev, "suppressed_since_last_alert": supp})]

    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        p, t, rid = msg.payload, msg.sim_time_s, msg.run_id
        if not msg.valid or p is None or t is None or rid is None:
            return []
        comp, dfr = int(p["compressor_reported"]), int(p["defrost_reported"])
        run = self.runs.get(rid)
        if run is None:
            self.runs[rid] = _CycleRun(t - self.dt, comp, dfr, self.p["realert_sim_s"])
            if len(self.runs) > MAX_RUNS:
                self.runs.popitem(last=False)
            return []
        self.runs.move_to_end(rid)
        if t <= run.last_t:      # stale / out-of-order sample (e.g. replayed): not a cycle observation
            return []
        out: list[AlertDraft] = []
        boundary = t - self.dt   # the new state started at the beginning of this step
        old_comp, old_dfr = run.state
        # ---- defrost segment
        if dfr != old_dfr:
            if dfr == 1:
                if run.last_defrost_start is not None:
                    gap = boundary - run.last_defrost_start
                    if gap < self.p["defrost_interval_min_s"]:
                        out += self._alert(run, msg, t, "defrost_too_frequent", "medium",
                                           f"defrost started {gap / 3600:.2f} sim-h after the previous one "
                                           f"(normal >= {self.p['defrost_interval_min_s'] / 3600:.1f} h)",
                                           {"interval_s": gap, "min_s": self.p["defrost_interval_min_s"]})
                run.defrost_start = boundary
                run.last_defrost_start = boundary
                run.defrost_first = False
            else:
                if run.defrost_start is not None and not run.defrost_first:
                    dur = boundary - run.defrost_start
                    if dur < self.p["defrost_min_s"]:
                        out += self._alert(run, msg, t, "defrost_too_short", "medium",
                                           f"reported defrost lasted {dur:.0f} s (normal >= {self.p['defrost_min_s']:.0f} s)",
                                           {"defrost_duration_s": dur, "min_s": self.p["defrost_min_s"]})
                run.defrost_start = None
                run.defrost_first = False
        if dfr == 1:
            run.off_had_defrost = True
        # ---- compressor segment
        if comp != old_comp:
            dur = boundary - run.seg_start
            run.switches.append(boundary)
            if not run.first_segment:
                if old_comp == 1 and dfr == 0 and dur < self.p["on_min_s"]:
                    # an ON segment ended by a defrost start is cut short on purpose (not counted)
                    out += self._alert(run, msg, t, "on_too_short", "high",
                                       f"compressor ON for only {dur:.0f} s (normal >= {self.p['on_min_s']:.0f} s)",
                                       {"on_duration_s": dur, "min_s": self.p["on_min_s"]})
                if old_comp == 0 and not run.off_had_defrost and dur < self.p["off_min_s"]:
                    out += self._alert(run, msg, t, "off_too_short", "high",
                                       f"compressor OFF for only {dur:.0f} s (normal >= {self.p['off_min_s']:.0f} s)",
                                       {"off_duration_s": dur, "min_s": self.p["off_min_s"]})
            run.first_segment = False
            run.seg_start = boundary
            if comp == 0:
                run.off_had_defrost = dfr == 1
        run.state = (comp, dfr)
        run.last_t = t
        # ---- ongoing checks
        while run.switches and t - run.switches[0] > 3600:
            run.switches.popleft()
        if len(run.switches) > self.p["switches_per_hour_max"]:
            out += self._alert(run, msg, t, "excessive_switching", "high",
                               f"{len(run.switches)} compressor switches in the last sim-hour "
                               f"(normal <= {self.p['switches_per_hour_max']:g})",
                               {"switches_last_hour": len(run.switches), "max": self.p["switches_per_hour_max"]})
        running = t - run.seg_start
        if comp == 1 and running > self.p["on_max_s"]:
            out += self._alert(run, msg, t, "on_too_long", "high",
                               f"compressor reported ON continuously for {running / 60:.0f} sim-min "
                               f"(normal <= {self.p['on_max_s'] / 60:.0f} min)",
                               {"on_duration_s": running, "max_s": self.p["on_max_s"], "ongoing": True,
                                "censored_start": run.first_segment})
        if comp == 0 and dfr == 0 and running > self.p["off_max_s"]:
            out += self._alert(run, msg, t, "off_too_long", "high",
                               f"compressor reported OFF continuously for {running / 60:.0f} sim-min "
                               f"(normal <= {self.p['off_max_s'] / 60:.0f} min)",
                               {"off_duration_s": running, "max_s": self.p["off_max_s"], "ongoing": True,
                                "censored_start": run.first_segment})
        if dfr == 1 and run.defrost_start is not None and t - run.defrost_start > self.p["defrost_max_s"]:
            d = t - run.defrost_start
            out += self._alert(run, msg, t, "defrost_too_long", "high",
                               f"defrost reported for {d / 60:.0f} sim-min (normal <= {self.p['defrost_max_s'] / 60:.0f} min)",
                               {"defrost_duration_s": d, "max_s": self.p["defrost_max_s"], "ongoing": True})
        if run.last_defrost_start is not None and t - run.last_defrost_start > self.p["defrost_interval_max_s"]:
            g = t - run.last_defrost_start
            out += self._alert(run, msg, t, "defrost_overdue", "medium",
                               f"no defrost for {g / 3600:.1f} sim-h (normal every <= "
                               f"{self.p['defrost_interval_max_s'] / 3600:.1f} h)",
                               {"since_last_defrost_s": g, "max_s": self.p["defrost_interval_max_s"]})
        return out


# --------------------------------------------------------------------------------------------- state consistency
class _StateRun:
    def __init__(self, realert: float) -> None:
        self.temps: deque[tuple[float, float]] = deque()          # (sim t, temperature)
        self.states: deque[tuple[float, int, int]] = deque()      # (sim t, comp, defrost) of controller samples
        self.pending: OrderedDict[float, dict[str, Any]] = OrderedDict()   # sim t -> {"ctrl": .., "power": ..}
        self.power_bad: deque[bool] = deque(maxlen=3)
        self.rl = _Realert(realert)


class StateConsistencyDetector(Detector):
    name = "state_consistency"
    version = "1"
    message_types = ("primary", "controller", "energy")

    def __init__(self, window_s: float = 600.0, on_rising_k_per_h: float = 1.0, off_falling_k_per_h: float = -1.0,
                 defrost_like_k_per_h: float = 7.0, standby_power_w: float = 5.0, compressor_power_w: float = 100.0,
                 heater_power_w: float = 300.0, power_tolerance_w: float = 25.0, power_k: int = 2,
                 realert_sim_s: float = 3600.0, min_samples: int = 30, dt_s: float = 10.0,
                 baseline_source: str | None = None) -> None:
        if window_s <= 0 or power_tolerance_w <= 0 or not 1 <= power_k <= 3 or min_samples < 3:
            raise ValueError("window_s > 0, power_tolerance_w > 0, 1 <= power_k <= 3, min_samples >= 3")
        super().__init__(window_s=window_s, on_rising_k_per_h=on_rising_k_per_h,
                         off_falling_k_per_h=off_falling_k_per_h, defrost_like_k_per_h=defrost_like_k_per_h,
                         standby_power_w=standby_power_w, compressor_power_w=compressor_power_w,
                         heater_power_w=heater_power_w, power_tolerance_w=power_tolerance_w, power_k=power_k,
                         realert_sim_s=realert_sim_s, min_samples=min_samples, dt_s=dt_s,
                         baseline_source=baseline_source)
        self.p = dict(self.params)
        self.runs: OrderedDict[str, _StateRun] = OrderedDict()

    def expected_power(self, comp: int, dfr: int) -> float:
        return self.p["standby_power_w"] + comp * self.p["compressor_power_w"] + dfr * self.p["heater_power_w"]

    def _run(self, rid: str) -> _StateRun:
        r = self.runs.get(rid)
        if r is None:
            r = self.runs[rid] = _StateRun(self.p["realert_sim_s"])
            if len(self.runs) > MAX_RUNS:
                self.runs.popitem(last=False)
        self.runs.move_to_end(rid)
        return r

    def _alert(self, run: _StateRun, msg: IngestedMessage, t: float, kind: str, severity: str, reason: str,
               ev: dict[str, Any]) -> list[AlertDraft]:
        ok, supp = run.rl.allow(kind, t)
        if not ok:
            return []
        return [_draft(msg, "state_consistency", severity, reason,
                       {"kind": kind, "sim_time_s": t, **ev, "suppressed_since_last_alert": supp})]

    @staticmethod
    def slope_k_per_h(pts: Iterable[tuple[float, float]]) -> float:
        xs, ys = zip(*pts)
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        sxx = sum((x - mx) ** 2 for x in xs)
        return 0.0 if sxx == 0 else sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx * 3600.0

    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        p, t, rid = msg.payload, msg.sim_time_s, msg.run_id
        if not msg.valid or p is None or t is None or rid is None:
            return []
        run = self._run(rid)
        w = self.p["window_s"]
        if msg.message_type == "controller":
            if run.states and t <= run.states[-1][0]:
                return []
            run.states.append((t, int(p["compressor_reported"]), int(p["defrost_reported"])))
            while run.states and t - run.states[0][0] > w + 2 * self.p["dt_s"]:
                run.states.popleft()
            return self._power_join(run, msg, t, ctrl=(int(p["compressor_reported"]), int(p["defrost_reported"])))
        if msg.message_type == "energy":
            return self._power_join(run, msg, t, power=float(p["power_w"]))
        # primary temperature
        if run.temps and t <= run.temps[-1][0]:
            return []
        run.temps.append((t, float(p["temperature_c"])))
        while run.temps and t - run.temps[0][0] > w:
            run.temps.popleft()
        return self._trend(run, msg, t)

    def _trend(self, run: _StateRun, msg: IngestedMessage, t: float) -> list[AlertDraft]:
        w = self.p["window_s"]
        if len(run.temps) < self.p["min_samples"] or t - run.temps[0][0] < w - 2 * self.p["dt_s"]:
            return []
        lo = run.temps[0][0]
        # reported states covering the window (a sample at s describes (s - dt, s])
        cover = [s for s in run.states if s[0] > lo]
        if not cover or cover[0][0] - self.p["dt_s"] > lo + self.p["dt_s"] or cover[-1][0] < t - self.p["dt_s"]:
            return []   # controller telemetry does not cover the window
        comps = {c for _, c, _ in cover}
        dfrs = {d for _, _, d in cover}
        slope = self.slope_k_per_h(run.temps)
        ev = {"slope_k_per_h": round(slope, 3), "window_s": w, "samples": len(run.temps),
              "temperature_first_c": run.temps[0][1], "temperature_last_c": run.temps[-1][1],
              "reported_compressor": sorted(comps), "reported_defrost": sorted(dfrs)}
        out: list[AlertDraft] = []
        if dfrs == {0}:
            if slope > self.p["defrost_like_k_per_h"]:
                out += self._alert(run, msg, t, "defrost_like_rise_unreported", "high",
                                   f"temperature rising at {slope:.1f} K/h (defrost-like, > "
                                   f"{self.p['defrost_like_k_per_h']:g}) while defrost is reported OFF", ev)
            if comps == {1} and slope > self.p["on_rising_k_per_h"]:
                out += self._alert(run, msg, t, "on_but_rising", "high",
                                   f"compressor reported ON for the whole {w / 60:.0f} min but the temperature rises "
                                   f"at {slope:.1f} K/h (> {self.p['on_rising_k_per_h']:g})", ev)
            if comps == {0} and slope < self.p["off_falling_k_per_h"]:
                out += self._alert(run, msg, t, "off_but_falling", "high",
                                   f"compressor reported OFF for the whole {w / 60:.0f} min but the temperature falls "
                                   f"at {slope:.1f} K/h (< {self.p['off_falling_k_per_h']:g})", ev)
        return out

    def _power_join(self, run: _StateRun, msg: IngestedMessage, t: float, ctrl: tuple[int, int] | None = None,
                    power: float | None = None) -> list[AlertDraft]:
        e = run.pending.setdefault(t, {})
        if ctrl is not None:
            e.setdefault("ctrl", ctrl)
        if power is not None:
            e.setdefault("power", power)
        while len(run.pending) > 50:
            run.pending.popitem(last=False)
        if "ctrl" not in e or "power" not in e:
            return []
        del run.pending[t]
        comp, dfr = e["ctrl"]
        exp = self.expected_power(comp, dfr)
        pw = e["power"]
        bad = abs(pw - exp) > self.p["power_tolerance_w"]
        run.power_bad.append(bad)
        if not bad or sum(list(run.power_bad)[-self.p["power_k"]:]) < self.p["power_k"]:
            return []
        heater = abs(pw - (self.p["standby_power_w"] + self.p["heater_power_w"])) <= self.p["power_tolerance_w"]
        kind = "heater_power_unreported" if heater and dfr == 0 else "power_mismatch"
        return self._alert(run, msg, t, kind, "high",
                           f"power {pw:.0f} W but reported compressor={comp} defrost={dfr} implies {exp:.0f} W"
                           + (" (heater-level power while defrost is reported OFF)" if kind == "heater_power_unreported"
                              else ""),
                           {"power_w": pw, "expected_power_w": exp, "reported_compressor": comp,
                            "reported_defrost": dfr, "tolerance_w": self.p["power_tolerance_w"],
                            "consecutive_mismatches": self.p["power_k"]})
