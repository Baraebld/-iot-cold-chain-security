from __future__ import annotations

import csv
import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from pc.attacks.attack_runner import SOURCE_INJECT, SOURCE_SIMULATOR, SOURCE_SUBSTITUTE, run_experiment
from pc.attacks.base import Attack, AttackContext, InjectedMessage, OneAttackOnly, active_attack
from pc.attacks.experiment import ExperimentConfig, load_experiment
from pc.attacks.null_attack import NullAttack
from pc.simulation.run_simulator import prepare_run_dir, run as run_baseline
from pc.tools.compare_ground_truth import compare_ground_truth, compare_reported
from shared.config_loader import DEFAULT_CONFIG_PATH, ConfigError, load_config
from shared.timeutil import parse_iso_z

APP = load_config(DEFAULT_CONFIG_PATH)
SIM_CFG = "experiments/configurations/baseline/baseline-001.yaml"


def write_cfg(tmp: Path, eid: str = "t-001", mode: str = "inject", start: float = 600, dur: float = 300,
              run: str = "1h", speedup: float = 0, targets: str = "[primary, controller, energy]",
              extra: str = "") -> Path:
    p = tmp / f"{eid}.yaml"
    p.write_text(f"""experiment_id: {eid}
simulation: {{config: {SIM_CFG}, seed: 1001, duration: {run}, speedup: {speedup}}}
attack:
  type: null_attack
  mode: {mode}
  start_offset_s: {start}
  duration_s: {dur}
  target_topics: {targets}
  params: {{}}
  expected_effect: test
{extra}""", encoding="utf-8")
    return p


class Recorder:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.acked, self.unacked = 0, 0

    def publish(self, topic: str, payload: str) -> int:
        self.sent.append((topic, payload))
        return 0

    def close(self) -> None:
        pass


class RecordingAttack(Attack):
    type_name = "recording"
    threat_scenario = "test"

    @classmethod
    def validate_params(cls, params: Any) -> None:
        pass

    def __init__(self, spec: Any) -> None:
        super().__init__(spec)
        self.events: list[tuple[str, float]] = []

    def on_start(self, ctx: AttackContext) -> None:
        self.events.append(("start", ctx.sim_time_s))

    def on_stop(self, ctx: AttackContext) -> None:
        self.events.append(("stop", ctx.sim_time_s))

    def inject(self, ctx: AttackContext) -> list[InjectedMessage]:
        assert self.is_active()
        self.events.append(("inject", ctx.sim_time_s))
        return []

    def substitute(self, ctx: AttackContext, topic_name: str, values: dict[str, Any]) -> dict[str, Any] | None:
        assert self.is_active()
        self.events.append(("substitute:" + topic_name, ctx.sim_time_s))
        return values


class OffsetAttack(RecordingAttack):
    """substitute: +5 K on the temperature; inject: one forged primary message per step."""

    def substitute(self, ctx: AttackContext, topic_name: str, values: dict[str, Any]) -> dict[str, Any] | None:
        return {**values, "temperature_c": round(values["temperature_c"] + 5, 3)}

    def inject(self, ctx: AttackContext) -> list[InjectedMessage]:
        legit = ctx.last_legit["primary"]
        return [InjectedMessage("primary", {**legit, "temperature_c": 2.0})]


class DropAttack(RecordingAttack):
    def substitute(self, ctx: AttackContext, topic_name: str, values: dict[str, Any]) -> dict[str, Any] | None:
        return None


def go(tmp: Path, cfg: ExperimentConfig, attack: Attack | None = None,
       sim: Recorder | None = None, att: Recorder | None = None) -> tuple[Any, Path, Recorder, Recorder]:
    sim, att = sim or Recorder(), att or Recorder()
    d = prepare_run_dir(tmp / "out", cfg.experiment_id, overwrite=True)
    res = run_experiment(cfg, APP, d, sim, att, attack)
    return res, d, sim, att


def sent_records(d: Path) -> list[dict[str, Any]]:
    return [json.loads(l) for l in (d / "sent_messages.jsonl").read_text(encoding="utf-8").splitlines()]


def labels(d: Path) -> dict[str, str]:
    rows = list(csv.DictReader((d / "labels.csv").open(encoding="utf-8")))
    assert len(rows) == 1
    return rows[0]


def with_type(cfg: ExperimentConfig, cls: type[Attack]) -> Attack:
    return cls(dataclasses.replace(cfg.attack, type=cls.type_name))


# --- window timing -------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["inject", "substitute"])
@pytest.mark.parametrize("start, dur", [(600, 300), (605, 300), (0, 60), (3590, 10), (10, 3590)])
def test_attack_active_exactly_within_window(tmp_path: Path, mode: str, start: float, dur: float) -> None:
    cfg = load_experiment(write_cfg(tmp_path, mode=mode, start=start, dur=dur))
    attack = with_type(cfg, RecordingAttack)
    res, d, _, _ = go(tmp_path, cfg, attack)
    steps = [10.0 * k for k in range(1, 361)]
    expected = [t for t in steps if start <= t < start + dur]
    kind = "inject" if mode == "inject" else "substitute:primary"
    active_times = [t for e, t in attack.events if e == kind]
    assert active_times == expected                                     # active in exactly these steps
    starts = [t for e, t in attack.events if e == "start"]
    stops = [t for e, t in attack.events if e == "stop"]
    assert starts == [expected[0]]
    first_after = next((t for t in steps if t >= start + dur), None)
    assert stops == [first_after if first_after is not None else steps[-1]]
    assert not attack.is_active() and active_attack() is None
    lab = labels(d)
    assert float(lab["start_sim_s"]) == expected[0] and int(lab["attacked_steps"]) == len(expected)
    assert float(lab["end_sim_s"]) == (first_after if first_after is not None else steps[-1] + 10)
    assert lab["truncated_by_run_end"] == str(first_after is None)
    assert int(lab["first_attacked_step"]) == expected[0] / 10 and int(lab["last_attacked_step"]) == expected[-1] / 10
    # every logged message carries the right attack_active flag
    for r in sent_records(d):
        assert r["attack_active"] == (start <= r["sim_time_s"] < start + dur)


def test_window_past_run_end_is_truncated(tmp_path: Path) -> None:
    cfg = load_experiment(write_cfg(tmp_path, start=3000, dur=3600))
    res, d, _, _ = go(tmp_path, cfg)
    lab = labels(d)
    assert lab["truncated_by_run_end"] == "True" and float(lab["end_sim_s"]) == 3610.0
    assert int(lab["attacked_steps"]) == 61 and float(lab["planned_end_sim_s"]) == 6600.0


def test_wall_clock_labels_bracket_the_attacked_messages(tmp_path: Path) -> None:
    # real pacing: speedup 3600 -> one 10 s step every 2.8 ms; 30 sim-min ~ 0.5 s wall
    cfg = load_experiment(write_cfg(tmp_path, run="30m", speedup=3600, start=600, dur=600))
    res, d, _, _ = go(tmp_path, cfg)
    lab = labels(d)
    w0, w1 = parse_iso_z(lab["start_wall_utc"]), parse_iso_z(lab["end_wall_utc"])
    recs = sent_records(d)
    for r in recs:
        ts = parse_iso_z(r["payload"]["timestamp"])
        if r["attack_active"]:
            assert w0 <= ts <= w1
        elif r["sim_time_s"] < 600:
            assert ts <= w0
        else:
            assert ts >= w1
    wall = parse_iso_z(recs[-1]["payload"]["timestamp"]) - parse_iso_z(recs[0]["payload"]["timestamp"])
    assert 0.4 < wall.total_seconds() < 2.0
    assert 0.12 < (w1 - w0).total_seconds() < 1.0   # 600 sim-s / 3600 = 0.167 s


# --- modes ---------------------------------------------------------------------------------------

def _baseline(tmp: Path, cfg: ExperimentConfig) -> Path:
    d = prepare_run_dir(tmp / "base", "b", overwrite=True)
    run_baseline(cfg.params, APP, "b", cfg.duration_s, 0, d, Recorder())
    return d


def test_null_control_identical_to_baseline(tmp_path: Path) -> None:
    cfg = load_experiment(write_cfg(tmp_path))
    res, d, sim, att = go(tmp_path, cfg)
    assert att.sent == [] and res.messages == {SOURCE_SIMULATOR: {"controller": 360, "energy": 360, "primary": 360}}
    base = _baseline(tmp_path, cfg)
    assert compare_ground_truth(base, d)[0]
    ok, lines = compare_reported(base, d)
    assert ok, lines


def test_substitute_changes_reported_values_but_never_ground_truth(tmp_path: Path) -> None:
    cfg = load_experiment(write_cfg(tmp_path, mode="substitute", targets="[primary]"))
    res, d, sim, att = go(tmp_path, cfg, with_type(cfg, OffsetAttack))
    assert compare_ground_truth(_baseline(tmp_path, cfg), d)[0]          # TrueState untouched
    assert att.sent == []                                                # MITM uses the simulator connection
    recs = sent_records(d)
    sub = [r for r in recs if r["source"] == SOURCE_SUBSTITUTE]
    assert len(sub) == 30 and all(r["topic_name"] == "primary" and r["attack_active"] for r in sub)
    for r in sub:
        assert r["payload"]["temperature_c"] == round(r["original_values"]["temperature_c"] + 5, 3)
    prim = [json.loads(p) for t, p in sim.sent if t == APP.topic("primary")]
    assert [p["sequence"] for p in prim] == list(range(1, 361))          # sequence continues normally
    assert {r["source"] for r in recs if r["topic_name"] != "primary"} == {SOURCE_SIMULATOR}


def test_substitute_drop_leaves_a_sequence_gap(tmp_path: Path) -> None:
    cfg = load_experiment(write_cfg(tmp_path, mode="substitute", targets="[energy]"))
    res, d, sim, _ = go(tmp_path, cfg, with_type(cfg, DropAttack))
    seqs = [json.loads(p)["sequence"] for t, p in sim.sent if t == APP.topic("energy")]
    assert seqs == [s for s in range(1, 361) if not 60 <= s < 90]       # steps 60..89 = t 600..890
    dropped = [r for r in sent_records(d) if not r["published"]]
    assert res.dropped == 30 and [r["dropped_sequence"] for r in dropped] == list(range(60, 90))
    assert compare_ground_truth(_baseline(tmp_path, cfg), d)[0]


def test_inject_publishes_in_parallel_as_attacker(tmp_path: Path) -> None:
    cfg = load_experiment(write_cfg(tmp_path, mode="inject", targets="[primary]"))
    res, d, sim, att = go(tmp_path, cfg, with_type(cfg, OffsetAttack))
    assert len(att.sent) == 30 and all(t == APP.topic("primary") for t, _ in att.sent)
    assert all(json.loads(p)["temperature_c"] == 2.0 for _, p in att.sent)
    assert res.messages[SOURCE_INJECT] == {"primary": 30}
    base = _baseline(tmp_path, cfg)
    assert compare_reported(base, d)[0]                                  # legit stream unchanged
    assert compare_ground_truth(base, d)[0]


def test_source_label_is_local_only(tmp_path: Path) -> None:
    cfg = load_experiment(write_cfg(tmp_path, mode="inject", targets="[primary]"))
    _, d, sim, att = go(tmp_path, cfg, with_type(cfg, OffsetAttack))
    for _, payload in sim.sent + att.sent:
        assert "source" not in json.loads(payload) and "attack_active" not in json.loads(payload)
    assert {r["source"] for r in sent_records(d)} == {SOURCE_SIMULATOR, SOURCE_INJECT}


# --- one attack only -----------------------------------------------------------------------------

def test_only_one_attack_can_be_active(tmp_path: Path) -> None:
    cfg = load_experiment(write_cfg(tmp_path))
    a, b = NullAttack(cfg.attack), NullAttack(cfg.attack)
    ctx = AttackContext("x", "dev", {}, 10, None)  # type: ignore[arg-type]
    a.start(ctx)
    try:
        with pytest.raises(OneAttackOnly):
            b.start(ctx)
        with pytest.raises(OneAttackOnly):   # a running experiment cannot add a second one either
            go(tmp_path, cfg)
    finally:
        a.stop(ctx)
    assert active_attack() is None
    b.start(ctx)
    b.stop(ctx)


def test_guard_released_when_attack_crashes(tmp_path: Path) -> None:
    class Boom(RecordingAttack):
        def inject(self, ctx: AttackContext) -> list[InjectedMessage]:
            raise RuntimeError("boom")

    cfg = load_experiment(write_cfg(tmp_path))
    with pytest.raises(RuntimeError, match="boom"):
        go(tmp_path, cfg, with_type(cfg, Boom))
    assert active_attack() is None


@pytest.mark.parametrize("kwargs, match", [
    ({"extra": "attacks: []"}, "only one attack"),
    ({"mode": "sniff"}, "attack.mode"),
    ({"targets": "[reference]"}, "target_topics"),
    ({"targets": "[]"}, "target_topics"),
    ({"start": 3600}, "lasts only"),
    ({"dur": 0}, "duration_s"),
    ({"start": -5}, "start_offset_s"),
])
def test_invalid_experiment_configs(tmp_path: Path, kwargs: dict[str, Any], match: str) -> None:
    with pytest.raises(ConfigError, match=match):
        load_experiment(write_cfg(tmp_path, **kwargs))


def test_attack_list_and_unknown_type_and_name_mismatch(tmp_path: Path) -> None:
    p = write_cfg(tmp_path)
    t = p.read_text(encoding="utf-8")
    p.write_text(t.split("attack:")[0] + "attack:\n  - {type: null_attack, mode: inject}\n  - {type: null_attack, mode: inject}\n",
                 encoding="utf-8")
    with pytest.raises(ConfigError, match="single mapping, not a list"):
        load_experiment(p)
    p.write_text("experiment_id: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid YAML"):
        load_experiment(p)
    p.write_text(t.replace("null_attack", "laser_beam"), encoding="utf-8")
    with pytest.raises(ConfigError, match="unknown attack type"):
        load_experiment(p)
    q = tmp_path / "other-name.yaml"
    q.write_text(t, encoding="utf-8")
    with pytest.raises(ConfigError, match="must be <experiment_id>.yaml"):
        load_experiment(q)
    p.write_text(t.replace("expected_effect: test", "expected_effect: ''"), encoding="utf-8")
    with pytest.raises(ConfigError, match="expected_effect"):
        load_experiment(p)


def test_registered_control_experiment_is_valid() -> None:
    cfg = load_experiment("experiments/configurations/attacks/control-001.yaml")
    assert cfg.attack.type == "null_attack" and cfg.params.seed == 1001 and cfg.duration_s == 86400
