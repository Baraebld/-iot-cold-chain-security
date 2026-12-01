"""Run one attack experiment (Task 2.1): simulator + exactly one attack, labelled.

    python -m pc.attacks.attack_runner control-001                          # id in experiments/configurations/attacks/
    python -m pc.attacks.attack_runner experiments/configurations/attacks/control-001.yaml --overwrite

Per step (sim_time_s t):
  1. attack window: start() at the first step with t >= start_offset_s, stop() at the first step
     with t >= start_offset_s + duration_s. The attack is active for start <= t < end.
  2. ground truth: the TrueState goes to ground_truth.csv (never modified by any attack)
  3. reported messages: built by the reporting layer. In SUBSTITUTE mode, target topics are handed to
     the attack while it is active, and its output (or a drop) replaces the device's message on the
     simulator connection.
  4. INJECT mode: the attack's own messages are published as MQTT user `attacker`, after the
     simulator's messages of the same step.

Output: datasets/attacks/<experiment_id>/
  ground_truth.csv      actual simulator state per step (same format as the baseline)
  sent_messages.jsonl   EVERY message published by the simulator AND the attacker, plus dropped ones.
                        A local "source" field (simulator | attacker_inject | attacker_substitute) is
                        never part of the MQTT payload.
  labels.csv            the attack interval in sim time and wall time
  metadata.json         config, git, start/end, attack description, expected and observed effect
  config/               experiment.yaml, simulation.yaml, default.yaml, params_resolved.json
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import platform
import shutil
import signal
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, TextIO

import numpy as np

from pc.attacks.base import INJECT, SUBSTITUTE, ATTACKER_MQTT_ROLE, Attack, AttackContext
from pc.attacks.experiment import ExperimentConfig, load_experiment, resolve_path
from pc.attacks.registry import create_attack
from pc.simulation.mqtt_publisher import MqttTransport, TelemetryPublisher, Transport
from pc.simulation.refrigerator import Refrigerator
from pc.simulation.reporting import REPORTED_TOPICS, IdentityReporter, InterceptingReporter
from pc.simulation.refrigerator import TrueState
from pc.simulation.run_simulator import GROUND_TRUTH_FIELDS, NullTransport, git_info, prepare_run_dir
from shared.config_loader import REPO_ROOT, AppConfig, ConfigError, load_config, load_credentials
from shared.timeutil import utc_now_iso

log = logging.getLogger("attack_runner")

SOURCE_SIMULATOR, SOURCE_INJECT, SOURCE_SUBSTITUTE = "simulator", "attacker_inject", "attacker_substitute"
DEFAULT_OUT_ROOT = REPO_ROOT / "datasets" / "attacks"
RNG_STREAM = 0xA77AC  # attack RNG = SeedSequence([simulation seed, RNG_STREAM]); independent of sensor noise
LABEL_FIELDS = ["experiment_id", "run_id", "label", "attack_type", "mode", "target_topics", "planned_start_sim_s",
                "planned_end_sim_s", "start_sim_s", "end_sim_s", "first_attacked_step", "last_attacked_step",
                "attacked_steps", "start_wall_utc", "end_wall_utc", "truncated_by_run_end"]


@dataclass
class AttackWindow:
    """Starts/stops the attack at simulated times and records the actual interval."""

    attack: Attack
    ctx: AttackContext
    start_sim_s: float | None = None
    end_sim_s: float | None = None
    first_step: int | None = None
    last_step: int | None = None
    steps: int = 0
    start_wall: str | None = None
    end_wall: str | None = None
    truncated: bool = False

    def update(self, step: int, sim_time_s: float) -> bool:
        """Call once per step BEFORE the step's messages are built. Returns: active in this step."""
        spec = self.attack.spec
        if spec.in_window(sim_time_s) and not self.attack.is_active() and self.start_sim_s is None:
            self.start_wall = utc_now_iso()
            self.attack.start(self.ctx)
            self.start_sim_s, self.first_step = sim_time_s, step
            log.info("attack %s STARTED at sim %.0f s (step %d, mode %s)", spec.type, sim_time_s, step, spec.mode)
        elif not spec.in_window(sim_time_s) and self.attack.is_active():
            self._stop(sim_time_s)
        if self.attack.is_active():
            self.steps += 1
            self.last_step = step
        return self.attack.is_active()

    def finish(self, last_sim_time_s: float, dt_s: float) -> None:
        if self.attack.is_active():
            self.truncated = True
            self._stop(last_sim_time_s + dt_s)

    def _stop(self, sim_time_s: float) -> None:
        self.end_wall = utc_now_iso()
        self.attack.stop(self.ctx)
        self.end_sim_s = sim_time_s
        log.info("attack %s STOPPED at sim %.0f s (%d steps attacked)", self.attack.spec.type, sim_time_s, self.steps)

    def label_row(self, experiment_id: str, run_id: str = "") -> dict[str, Any]:
        s = self.attack.spec
        return {"experiment_id": experiment_id, "run_id": run_id or experiment_id, "label": "attack", "attack_type": s.type, "mode": s.mode,
                "target_topics": ";".join(s.target_topics), "planned_start_sim_s": s.start_offset_s,
                "planned_end_sim_s": s.end_offset_s, "start_sim_s": self.start_sim_s, "end_sim_s": self.end_sim_s,
                "first_attacked_step": self.first_step, "last_attacked_step": self.last_step,
                "attacked_steps": self.steps, "start_wall_utc": self.start_wall, "end_wall_utc": self.end_wall,
                "truncated_by_run_end": self.truncated}


class _AttackInterceptor:
    """Adapter: the reporting layer's interception hook -> the attack's substitute() (SUBSTITUTE mode)."""

    def __init__(self, attack: Attack, ctx: AttackContext) -> None:
        self.attack, self.ctx = attack, ctx

    def intercepts(self, topic_name: str, sim_time_s: float) -> bool:
        s = self.attack.spec
        return self.attack.is_active() and s.mode == SUBSTITUTE and topic_name in s.target_topics

    def intercept(self, topic_name: str, sim_time_s: float, values: dict[str, Any]) -> dict[str, Any] | None:
        return self.attack.substitute(self.ctx, topic_name, values)


# Reported values next to the actual ones (Task 2.4): what the DEVICE PATH published for this step (after a
# substitute-mode rewrite; empty if dropped). Attacker-injected messages are NOT here: see sent_messages.jsonl.
REPORTED_COLUMNS = {
    "primary": {"temperature_c": "reported_temperature_c"},
    "controller": {"compressor_reported": "reported_compressor", "defrost_reported": "reported_defrost"},
    "energy": {"power_w": "reported_power_w", "energy_wh_cumulative": "reported_energy_wh_cumulative"},
}
REPORTED_FIELDS = [c for m in REPORTED_COLUMNS.values() for c in m.values()]


class AttackGroundTruthWriter:
    """ground_truth.csv of an attack run: the model columns (ACTUAL state, as in the baseline) followed by
    reported_* columns. The actual columns are never derived from what was reported."""

    def __init__(self, path: Path) -> None:
        self._fh = path.open("w", newline="", encoding="utf-8")
        self._w = csv.DictWriter(self._fh, fieldnames=GROUND_TRUTH_FIELDS + REPORTED_FIELDS, lineterminator="\n")
        self._w.writeheader()
        self.rows = 0

    def write(self, state: TrueState, wall_time: str, reported: dict[str, Any]) -> None:
        row = {"wall_time": wall_time, **state.to_dict(), **reported}
        row["defrost_source"] = row["defrost_source"] or ""
        self._w.writerow(row)
        self.rows += 1

    def close(self) -> None:
        self._fh.close()


def _note_reported(reported: dict[str, Any], name: str, payload: dict[str, Any]) -> None:
    for field_name, col in REPORTED_COLUMNS.get(name, {}).items():
        reported[col] = payload.get(field_name)


@dataclass
class ExperimentResult:
    run_dir: Path
    steps: int
    completed: bool
    labels: dict[str, Any]
    messages: dict[str, dict[str, int]] = field(default_factory=dict)  # source -> topic_name -> published count
    dropped: int = 0
    fault_labels: list[dict[str, Any]] = field(default_factory=list)
    override_labels: list[dict[str, Any]] = field(default_factory=list)


class _SentLog:
    def __init__(self, path: Path) -> None:
        self._fh: TextIO = path.open("w", encoding="utf-8", newline="\n")
        self.published: Counter[tuple[str, str]] = Counter()
        self.dropped = 0

    def write(self, rec: dict[str, Any]) -> None:
        self._fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
        if rec["published"]:
            self.published[(rec["source"], rec["topic_name"])] += 1
        else:
            self.dropped += 1

    def close(self) -> None:
        self._fh.close()

    def by_source(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for (src, name), n in sorted(self.published.items()):
            out.setdefault(src, {})[name] = n
        return out


def run_experiment(
    cfg: ExperimentConfig,
    app: AppConfig,
    run_dir: Path,
    sim_transport: Transport,
    attacker_transport: Transport,
    attack: Attack | None = None,
    run_id: str | None = None,
    stop_flag: Callable[[], bool] = lambda: False,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    fridge: Refrigerator | None = None,
    on_step: Callable[[TrueState, str], None] | None = None,
) -> ExperimentResult:
    attack = attack or create_attack(cfg.attack)
    p = cfg.params
    dt = p.dt_s
    run_id = run_id or cfg.experiment_id
    ctx = AttackContext(cfg.experiment_id, app.device_id, dict(app.topics), dt,
                        np.random.default_rng(np.random.SeedSequence([p.seed, RNG_STREAM])), run_id=run_id)
    fridge = fridge or Refrigerator(p)   # Task 3.6: a ReferenceCoupledRefrigerator in reference-coupled mode
    for f in cfg.faults:  # PHYSICAL scenario events (not the attack), via the model's override hooks
        if f.type == "short_cycle":
            fridge.force_short_cycle(f.start_offset_s, f.duration_s, f.on_s, f.off_s)
        elif f.type == "degraded_compressor":
            fridge.force_degraded_compressor(f.start_offset_s, f.duration_s, f.power_factor, f.cooling_factor)
        else:
            fridge.force_defrost(f.start_offset_s, f.duration_s)
    overrides = attack.physical_overrides(dt)
    if overrides and not attack.modifies_ground_truth:
        raise ValueError(f"{attack.type_name} returned physical overrides but does not declare modifies_ground_truth")
    for o in overrides:  # the ONE kind of attack allowed to change the actual state (Task 2.4)
        fridge.force_defrost(o.start_s, o.duration_s)
    forced: list[tuple[int, float, str]] = []  # steps where a forced defrost was actually running
    faulted: list[tuple[int, float, str, str]] = []  # steps where a fault override (short_cycle, ...) actually ran
    sim_pub = TelemetryPublisher(sim_transport, dict(app.topics), app.device_id, run_id)
    reporter = InterceptingReporter(IdentityReporter(), _AttackInterceptor(attack, ctx))
    window = AttackWindow(attack, ctx)
    gt = AttackGroundTruthWriter(run_dir / "ground_truth.csv")
    sent = _SentLog(run_dir / "sent_messages.jsonl")
    n_steps = int(round(cfg.duration_s / dt))
    wall_per_step = dt / cfg.speedup if cfg.speedup > 0 else 0.0
    completed, last_t = False, 0.0
    start = monotonic()
    try:
        for k in range(1, n_steps + 1):
            if stop_flag():
                break
            state = fridge.step()
            t = last_t = state.sim_time_s
            ctx.sim_time_s = t
            active = window.update(k, t)
            wall_now = utc_now_iso()
            reported: dict[str, Any] = {}
            if state.defrost_source and "forced" in state.defrost_source:
                forced.append((k, t, wall_now))
            if fridge.fault_active:
                faulted.append((k, t, wall_now, fridge.fault_active))
            base = {"step": k, "sim_time_s": t, "attack_active": active}

            for name, values in reporter.report(state).items():
                if name in reporter.intercepted:
                    orig = reporter.originals[name]
                    if values is None:  # dropped in transit: the device used up a sequence number
                        topic, payload = sim_pub.build(name, t, orig)
                        sent.write({"source": SOURCE_SUBSTITUTE, **base, "topic": topic, "topic_name": name,
                                    "published": False, "dropped": True, "publish_rc": None,
                                    "dropped_sequence": payload["sequence"], "wall_time": payload["timestamp"],
                                    "payload": None, "original_values": orig})
                        continue
                    topic, payload = sim_pub.build(name, t, values)
                    rc = sim_pub.send(topic, payload)
                    _note_reported(reported, name, payload)
                    sent.write({"source": SOURCE_SUBSTITUTE, **base, "topic": topic, "topic_name": name,
                                "published": True, "publish_rc": rc, "payload": payload, "original_values": orig})
                elif values is not None:
                    topic, payload, rc = sim_pub.publish(name, t, values)
                    _note_reported(reported, name, payload)
                    sent.write({"source": SOURCE_SIMULATOR, **base, "topic": topic, "topic_name": name,
                                "published": True, "publish_rc": rc, "payload": payload})
                    ctx.last_legit[name] = dict(payload)

            gt.write(state, wall_now, reported)
            if on_step is not None:
                on_step(state, wall_now)

            if active and attack.spec.mode == INJECT:
                for msg in attack.inject(ctx):
                    if msg.topic_name not in REPORTED_TOPICS:
                        raise ValueError(f"attack tried to publish to {msg.topic_name!r}")
                    topic = app.topics[msg.topic_name]
                    rc = attacker_transport.publish(topic, json.dumps(msg.payload, separators=(",", ":")))
                    sent.write({"source": SOURCE_INJECT, **base, "topic": topic, "topic_name": msg.topic_name,
                                "published": True, "publish_rc": rc, "payload": msg.payload})

            if k % max(1, n_steps // 10) == 0:
                log.info("step %d/%d  sim %.0f min  attack %s", k, n_steps, t / 60, "ACTIVE" if active else "-")
            deadline = start + k * wall_per_step
            while not stop_flag():
                remaining = deadline - monotonic()
                if remaining <= 0:
                    break
                sleep(min(0.2, remaining))
        else:
            completed = True
    finally:
        window.finish(last_t, dt)
        gt.close()
        sent.close()
    labels = window.label_row(cfg.experiment_id, run_id)
    fault_rows = _fault_labels(cfg, run_id, forced, dt, faulted)
    override_rows = [_forced_row(cfg.experiment_id, run_id, "ground_truth_override", attack.type_name,
                                 f"physical:{o.kind}", o.start_s, o.duration_s, forced, dt) for o in overrides]
    with (run_dir / "labels.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=LABEL_FIELDS, lineterminator="\n")
        w.writeheader()
        if window.start_sim_s is not None:
            w.writerow(labels)
        w.writerows(fault_rows)
        w.writerows(override_rows)
    return ExperimentResult(run_dir, gt.rows, completed, labels, sent.by_source(), sent.dropped, fault_rows,
                            override_rows)


def _forced_row(experiment_id: str, run_id: str, label: str, typ: str, mode: str, start: float, dur: float,
                forced: list[tuple[int, float, str]], dt: float) -> dict[str, Any]:
    """Label row with the interval a forced defrost ACTUALLY ran for a planned window
    (its start can be deferred by the compressor's minimum ON time)."""
    hit = [(k, t, w) for k, t, w in forced if start <= t - dt + 1e-9 < start + dur + 600]
    return {"experiment_id": experiment_id, "run_id": run_id, "label": label,
            "attack_type": typ, "mode": mode, "target_topics": "",
            "planned_start_sim_s": start, "planned_end_sim_s": start + dur,
            "start_sim_s": hit[0][1] - dt if hit else None, "end_sim_s": hit[-1][1] if hit else None,
            "first_attacked_step": hit[0][0] if hit else None, "last_attacked_step": hit[-1][0] if hit else None,
            "attacked_steps": len(hit), "start_wall_utc": hit[0][2] if hit else None,
            "end_wall_utc": hit[-1][2] if hit else None, "truncated_by_run_end": False}


def _fault_labels(cfg: ExperimentConfig, run_id: str, forced: list[tuple[int, float, str]],
                  dt: float, faulted: list[tuple[int, float, str, str]] | None = None) -> list[dict[str, Any]]:
    """One row per scenario fault (a physical event that is NOT the attack), with the steps it actually ran."""
    return [_forced_row(cfg.experiment_id, run_id, "scenario_fault", f.type, "", f.start_offset_s, f.duration_s,
                        [x[:3] for x in (faulted or []) if x[3] == f.type] if f.type != "forced_defrost" else forced, dt)
            for f in cfg.faults]


def _write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, default=str) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run one attack experiment (Task 2.1).")
    ap.add_argument("experiment", help="experiment YAML path or id (experiments/configurations/attacks/<id>.yaml)")
    ap.add_argument("--out-root", default=str(DEFAULT_OUT_ROOT))
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--run-id", help="run_id in payloads and output folder name (default: experiment_id). "
                    "Use it for repeats, e.g. spoof-offset-sub.r2")
    ap.add_argument("--no-mqtt", action="store_true", help="publish nothing (offline dry run)")
    ap.add_argument("--no-clock", action="store_true", help="skip the Pi-PC clock offset measurement")
    ap.add_argument("--app-config")
    ap.add_argument("--secrets")
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args(argv)
    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s.%(msecs)03dZ %(levelname)s %(name)s: %(message)s",
                        datefmt="%Y-%m-%dT%H:%M:%S")
    logging.Formatter.converter = time.gmtime

    try:
        cfg = load_experiment(resolve_path(args.experiment))
        app = load_config(args.app_config)
        run_id = args.run_id or cfg.experiment_id
        run_dir = prepare_run_dir(Path(args.out_root), run_id, args.overwrite)
        sim_creds = None if args.no_mqtt else load_credentials("simulator", args.secrets)
        att_creds = None if args.no_mqtt or cfg.attack.mode != INJECT else load_credentials(ATTACKER_MQTT_ROLE, args.secrets)
        coupled = cfg.sim_mode == "reference-coupled"
        if coupled and args.no_mqtt:
            raise ConfigError("reference-coupled experiments need MQTT (the DHT11 readings come from the broker)")
        ref_creds = load_credentials("simreader", args.secrets) if coupled else None
    except ConfigError as exc:
        log.error("%s", exc)
        return 2
    attack = create_attack(cfg.attack)

    cfg_dir = run_dir / "config"
    shutil.copy2(cfg.source_path, cfg_dir / "experiment.yaml")
    shutil.copy2(cfg.sim_config_path, cfg_dir / "simulation.yaml")
    shutil.copy2(app.source_path, cfg_dir / "default.yaml")
    _write_json(cfg_dir / "params_resolved.json", cfg.params.to_dict())

    sim_tr: Any = NullTransport()
    att_tr: Any = NullTransport()
    if not args.no_mqtt:
        sim_tr = MqttTransport(app.broker.host, app.broker.port, sim_creds, f"coldchain-sim-{run_id}",
                               app.broker.qos, app.broker.keepalive_s)
        if att_creds is not None:
            att_tr = MqttTransport(app.broker.host, app.broker.port, att_creds,
                                   f"coldchain-attacker-{run_id}", app.broker.qos, app.broker.keepalive_s)
        for name, tr in (("simulator", sim_tr), ("attacker", att_tr)):
            if isinstance(tr, MqttTransport) and not tr.wait_connected(10):
                log.warning("%s connection not up after 10 s; messages are queued", name)

    coupling = None
    if coupled:
        from pc.simulation.coupled_setup import start_coupling
        try:
            coupling = start_coupling(app, ref_creds, run_id, run_dir, cfg.params, cfg.coupling["window_s"],
                                      cfg.coupling["max_age_s"])
        except ConfigError as exc:
            log.error("%s", exc)
            sim_tr.close()
            att_tr.close()
            return 2

    clock: dict[str, Any] = {}
    measure_clock = not (args.no_clock or args.no_mqtt)
    if measure_clock:
        from pc.tools.clock_offset import measure
        clock["before"] = measure()

    meta: dict[str, Any] = {
        "experiment_id": cfg.experiment_id,
        "run_id": run_id,
        "data_origin": "simulated",
        "description": cfg.description,
        "attack": attack.describe(),
        "expected_effect": cfg.attack.expected_effect,
        "observed_effect": {"status": "pending", "summary": None,
                            "note": "filled in by the attack-verification step of the attack's task (Part 2)"},
        "mode": cfg.sim_mode,
        "physical_setup": (cfg.coupling or {}).get("physical_setup"),
        "reference_coupling": None,
        "simulation": {"config": cfg.sim_config_path.relative_to(REPO_ROOT).as_posix(), "seed": cfg.params.seed,
                       "duration_sim_s": cfg.duration_s, "dt_s": cfg.params.dt_s, "speedup": cfg.speedup,
                       "device_id": app.device_id},
        "mqtt": None if args.no_mqtt else {
            "host": app.broker.host, "port": app.broker.port, "qos": app.broker.qos,
            "simulator_user": "simulator",
            "attacker_user": ATTACKER_MQTT_ROLE if cfg.attack.mode == INJECT else None,
            "topics": {k: app.topics[k] for k in REPORTED_TOPICS}},
        "experiment_config": cfg.raw,
        "ground_truth_modified": bool(attack.modifies_ground_truth and attack.physical_overrides(cfg.params.dt_s)),
        "ground_truth_modification": None if not attack.physical_overrides(cfg.params.dt_s) else {
            "reason": attack.ground_truth_reason,
            "overrides": [dict(kind=o.kind, start_s=o.start_s, duration_s=o.duration_s)
                          for o in attack.physical_overrides(cfg.params.dt_s)],
            "how": "Refrigerator.force_defrost override hook (heater ON, compressor OFF); actual interval in labels.csv (label=ground_truth_override) and ground_truth.csv (defrost_source=forced)"},
        "scenario_faults": [dict(type=f.type, start_offset_s=f.start_offset_s, duration_s=f.duration_s,
                                 description=f.description,
                                 **({"on_s": f.on_s, "off_s": f.off_s} if f.type == "short_cycle" else {}),
                                 **({"power_factor": f.power_factor, "cooling_factor": f.cooling_factor}
                                    if f.type == "degraded_compressor" else {}))
                            for f in cfg.faults],
        "started_utc": utc_now_iso(),
        "timestamp_semantics": "payload 'timestamp' = UTC wall-clock publish time; 'sim_time_s' = simulated time",
        "git": git_info(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "argv": sys.argv[1:] if argv is None else argv,
        "files": ["ground_truth.csv", "sent_messages.jsonl", "labels.csv", "metadata.json", "config/experiment.yaml",
                  "config/simulation.yaml", "config/default.yaml", "config/params_resolved.json"],
    }
    _write_json(run_dir / "metadata.json", meta)

    stop = {"flag": False}

    def _stop(*_: Any) -> None:
        log.info("stop requested")
        stop["flag"] = True

    signal.signal(signal.SIGINT, _stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _stop)

    log.info("experiment %s: %s %s, window %.0f-%.0f sim-s, run %.0f sim-s at speedup %g", cfg.experiment_id,
             cfg.attack.type, cfg.attack.mode, cfg.attack.start_offset_s, cfg.attack.end_offset_s, cfg.duration_s,
             cfg.speedup)
    try:
        res = run_experiment(cfg, app, run_dir, sim_tr, att_tr, attack, run_id=run_id, stop_flag=lambda: stop["flag"],
                             fridge=coupling.fridge if coupling else None,
                             on_step=coupling.on_step if coupling else None)
    finally:
        sim_tr.close()
        att_tr.close()
        if coupling is not None:
            coupling.close()
            meta["reference_coupling"] = coupling.metadata()
            meta["files"].append("reference_coupling.csv")
    if measure_clock:
        clock["after"] = measure()

    meta.update(
        finished_utc=utc_now_iso(),
        completed=res.completed,
        steps=res.steps,
        labels=res.labels,
        fault_labels=res.fault_labels,
        ground_truth_override_labels=res.override_labels,
        messages_published=res.messages,
        messages_dropped=res.dropped,
        acknowledged={"simulator": getattr(sim_tr, "acked", None), "attacker": getattr(att_tr, "acked", None)},
        unacknowledged={"simulator": getattr(sim_tr, "unacked", None), "attacker": getattr(att_tr, "unacked", None)},
        clock_offset=clock or None,
    )
    _write_json(run_dir / "metadata.json", meta)
    log.info("done: %s steps=%d messages=%s dropped=%d labels=%s..%s -> %s",
             "completed" if res.completed else "STOPPED EARLY", res.steps, res.messages, res.dropped,
             res.labels["start_sim_s"], res.labels["end_sim_s"], run_dir)
    return 0 if res.completed else 1


if __name__ == "__main__":
    sys.exit(main())
