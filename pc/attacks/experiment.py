"""Experiment YAML (experiments/configurations/attacks/<experiment_id>.yaml): load and validate.

    experiment_id: control-001
    description: ...
    simulation:
      config: experiments/configurations/baseline/baseline-001.yaml   # simulator config (repo-relative)
      seed: 1001                # optional; overrides the config's seed
      duration: 24h             # simulated; s/m/h/d
      speedup: 1000             # 0 = as fast as possible
    attack:                     # exactly ONE attack (a list or an `attacks:` key is refused)
      type: null_attack
      mode: inject              # inject | substitute
      start_offset_s: 14400     # simulated seconds after run start
      duration_s: 14400
      target_topics: [primary]  # subset of primary / controller / energy
      params: {}                # attack-specific ("intensity" etc.)
      expected_effect: ...
"""

from __future__ import annotations

import argparse
import dataclasses
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from pc.attacks.base import MODES, AttackSpec
from pc.attacks.registry import create_attack
from pc.simulation.params import SimulationParams, load_simulation_params
from pc.simulation.reporting import REPORTED_TOPICS
from pc.simulation.run_simulator import parse_duration
from shared.config_loader import REPO_ROOT, ConfigError

EXPERIMENTS_DIR = REPO_ROOT / "experiments" / "configurations" / "attacks"
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")


FAULT_TYPES = ("forced_defrost", "short_cycle", "degraded_compressor")


@dataclass(frozen=True)
class ScenarioFault:
    """A PHYSICAL event in the simulated appliance (not an attack), applied through the model's
    documented override hook. It changes the TrueState and is recorded in labels.csv (label = "scenario_fault",
    actual steps) and, for forced_defrost, in ground_truth.csv (defrost_source = "forced"); a short_cycle shows in
    ground_truth.csv as the true compressor_actual switching.
      forced_defrost: heater ON / compressor OFF for the window (e.g. stuck defrost heater)
      short_cycle:    compressor ON on_s / OFF off_s alternately, thermostat and min ON/OFF protection bypassed
                      (chattering relay / failed protection timer) - needs on_s and off_s
      degraded_compressor: running compressor draws power_factor x rated power and delivers cooling_factor x
                      rated cooling (worn compressor / refrigerant leak) - needs power_factor and cooling_factor"""

    type: str
    start_offset_s: float
    duration_s: float
    description: str
    on_s: float | None = None
    off_s: float | None = None
    power_factor: float | None = None
    cooling_factor: float | None = None


@dataclass(frozen=True)
class ExperimentConfig:
    experiment_id: str
    description: str
    sim_config_path: Path
    params: SimulationParams      # seed override applied
    duration_s: float
    speedup: float
    attack: AttackSpec
    source_path: Path
    raw: dict[str, Any]
    faults: tuple[ScenarioFault, ...] = ()
    dataset: dict[str, Any] | None = None  # Task 2.5: split, role, control / baseline
    sim_mode: str = "standalone"           # Task 3.6: or "reference-coupled" (true temperature from the DHT11)
    coupling: dict[str, Any] | None = None  # reference-coupled: window_s, max_age_s, physical_setup


SPLITS = ("development", "evaluation")
SIM_MODES = ("standalone", "reference-coupled")
ROLES = ("attack", "control")


def _parse_dataset(raw: dict[str, Any], eid: str) -> dict[str, Any] | None:
    """Optional `dataset:` section (Task 2.5):
        split: development | evaluation
        role: attack (default) | control
        control: <experiment_id>   attacks: the control run with the same simulation config, seed and faults
        baseline: <run_id>         controls: the Part 1 baseline run with the same simulation config and seed
    """
    ds = raw.get("dataset")
    if ds is None:
        return None
    if not isinstance(ds, dict):
        raise ConfigError("dataset must be a mapping")
    unknown = set(ds) - {"split", "role", "control", "baseline"}
    if unknown:
        raise ConfigError(f"dataset: unknown keys {sorted(unknown)}")
    if ds.get("split") not in SPLITS:
        raise ConfigError(f"dataset.split must be one of {SPLITS}")
    role = ds.get("role", "attack")
    if role not in ROLES:
        raise ConfigError(f"dataset.role must be one of {ROLES}")
    if role == "attack" and not isinstance(ds.get("control"), str):
        raise ConfigError("dataset.control (experiment_id of the matching control run) is required for an attack")
    if role == "control" and "control" in ds:
        raise ConfigError("a control run has no dataset.control")
    if ds.get("control") == eid:
        raise ConfigError("an experiment cannot be its own control")
    return {"split": ds["split"], "role": role, "control": ds.get("control"), "baseline": ds.get("baseline")}


def _parse_faults(raw: dict[str, Any], run_s: float) -> tuple[ScenarioFault, ...]:
    sc = raw.get("scenario")
    if sc is None:
        return ()
    if not isinstance(sc, dict) or not isinstance(sc.get("faults", []), list):
        raise ConfigError("scenario must be a mapping with a `faults:` list")
    out = []
    for i, f in enumerate(sc.get("faults", [])):
        if not isinstance(f, dict) or f.get("type") not in FAULT_TYPES:
            raise ConfigError(f"scenario.faults[{i}].type must be one of {FAULT_TYPES}")
        start = _num(f, "start_offset_s", f"scenario.faults[{i}]", 0)
        dur = _num(f, "duration_s", f"scenario.faults[{i}]", 0, exclusive=True)
        if start >= run_s:
            raise ConfigError(f"scenario.faults[{i}] starts after the run ends")
        desc = str(f.get("description", "")).strip()
        if not desc:
            raise ConfigError(f"scenario.faults[{i}].description is required (what physical event this models)")
        on_s = off_s = None
        if f["type"] == "short_cycle":
            on_s = _num(f, "on_s", f"scenario.faults[{i}]", 0, exclusive=True)
            off_s = _num(f, "off_s", f"scenario.faults[{i}]", 0, exclusive=True)
        elif "on_s" in f or "off_s" in f:
            raise ConfigError(f"scenario.faults[{i}]: on_s/off_s only apply to short_cycle")
        pf = cf = None
        if f["type"] == "degraded_compressor":
            pf = _num(f, "power_factor", f"scenario.faults[{i}]", 0, exclusive=True)
            cf = _num(f, "cooling_factor", f"scenario.faults[{i}]", 0)
            if cf > 1:
                raise ConfigError(f"scenario.faults[{i}].cooling_factor must be <= 1")
        elif "power_factor" in f or "cooling_factor" in f:
            raise ConfigError(f"scenario.faults[{i}]: power_factor/cooling_factor only apply to degraded_compressor")
        out.append(ScenarioFault(f["type"], start, dur, desc, on_s, off_s, pf, cf))
    return tuple(out)


def _num(d: dict[str, Any], key: str, where: str, minimum: float, exclusive: bool = False) -> float:
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ConfigError(f"{where}.{key} must be a number")
    if v < minimum or (exclusive and v == minimum):
        raise ConfigError(f"{where}.{key}={v} must be {'>' if exclusive else '>='} {minimum}")
    return float(v)


def resolve_path(ref: str) -> Path:
    """An experiment file path, or a bare experiment id in experiments/configurations/attacks/."""
    p = Path(ref)
    if p.suffix in (".yaml", ".yml") or p.exists():
        return p
    return EXPERIMENTS_DIR / f"{ref}.yaml"


def load_experiment(path: str | Path) -> ExperimentConfig:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"experiment file not found: {path}") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path}: {exc}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: root must be a mapping")
    if "attacks" in raw:
        raise ConfigError("only one attack per experiment: use a single `attack:` mapping, not `attacks:`")

    eid = raw.get("experiment_id")
    if not isinstance(eid, str) or not ID_RE.fullmatch(eid):
        raise ConfigError("experiment_id must match [A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
    if path.stem != eid:
        raise ConfigError(f"file name {path.name} must be <experiment_id>.yaml ({eid}.yaml)")

    sim = raw.get("simulation")
    if not isinstance(sim, dict):
        raise ConfigError("missing `simulation:` mapping")
    if not isinstance(sim.get("config"), str):
        raise ConfigError("simulation.config must be a path to a simulation YAML")
    sim_path = REPO_ROOT / sim["config"]
    params = load_simulation_params(sim_path)
    if "seed" in sim:
        seed = sim["seed"]
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
            raise ConfigError("simulation.seed must be a non-negative integer")
        params = dataclasses.replace(params, seed=seed)
    try:
        duration_s = parse_duration(str(sim.get("duration", "")))
    except argparse.ArgumentTypeError as exc:
        raise ConfigError(f"simulation.duration: {exc}") from None
    speedup = _num(sim, "speedup", "simulation", 0)
    params = dataclasses.replace(params, speedup=speedup)
    sim_mode = sim.get("mode", "standalone")
    if sim_mode not in SIM_MODES:
        raise ConfigError(f"simulation.mode must be one of {SIM_MODES}")
    coupling = None
    if sim_mode == "reference-coupled":
        # Task 3.6: the PHYSICAL ESP8266/DHT11 drives the true temperature (Task 3.2); real time only
        if speedup != 1:
            raise ConfigError("simulation.mode reference-coupled needs real time (speedup: 1)")
        c = sim.get("coupling", {}) or {}
        if not isinstance(c, dict) or set(c) - {"window_s", "max_age_s", "physical_setup"}:
            raise ConfigError("simulation.coupling: only window_s, max_age_s, physical_setup")
        coupling = {"window_s": float(c.get("window_s", 60.0)), "max_age_s": float(c.get("max_age_s", 30.0)),
                    "physical_setup": c.get("physical_setup")}
    elif "coupling" in sim:
        raise ConfigError("simulation.coupling only applies to mode reference-coupled")

    a = raw.get("attack")
    if isinstance(a, list):
        raise ConfigError("only one attack per experiment: `attack:` must be a single mapping, not a list")
    if not isinstance(a, dict):
        raise ConfigError("missing `attack:` mapping")
    mode = a.get("mode")
    if mode not in MODES:
        raise ConfigError(f"attack.mode must be one of {MODES}")
    targets = a.get("target_topics")
    if not isinstance(targets, list) or not targets or not set(targets) <= set(REPORTED_TOPICS) \
            or len(set(targets)) != len(targets):
        raise ConfigError(f"attack.target_topics must be a non-empty list of distinct {REPORTED_TOPICS}")
    pr = a.get("params", {}) or {}
    if not isinstance(pr, dict):
        raise ConfigError("attack.params must be a mapping")
    spec = AttackSpec(
        type=str(a.get("type")),
        mode=mode,
        start_offset_s=_num(a, "start_offset_s", "attack", 0),
        duration_s=_num(a, "duration_s", "attack", 0, exclusive=True),
        target_topics=tuple(targets),
        params=pr,
        expected_effect=str(a.get("expected_effect", "")).strip(),
    )
    if not spec.expected_effect:
        raise ConfigError("attack.expected_effect must be stated (what should change, and where)")
    if spec.start_offset_s >= duration_s:
        raise ConfigError(f"attack starts at {spec.start_offset_s} s but the run lasts only {duration_s} s")
    try:
        create_attack(spec)  # type exists, mode supported, params valid
    except ValueError as exc:
        raise ConfigError(f"attack: {exc}") from None
    return ExperimentConfig(eid, str(raw.get("description", "")).strip(), sim_path, params, duration_s, speedup, spec,
                            path, raw, _parse_faults(raw, duration_s), _parse_dataset(raw, eid), sim_mode, coupling)
