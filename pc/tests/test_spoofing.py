"""Task 2.2: temperature spoofing attack, scenario faults, verification and repeat comparison (offline)."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from pc.attacks.attack_runner import SOURCE_INJECT, SOURCE_SIMULATOR, SOURCE_SUBSTITUTE, run_experiment
from pc.attacks.compare_runs import compare
from pc.attacks.experiment import EXPERIMENTS_DIR, ExperimentConfig, load_experiment
from pc.attacks.registry import create_attack
from pc.attacks.verify_attack import effect
from pc.simulation.run_simulator import prepare_run_dir
from shared.config_loader import DEFAULT_CONFIG_PATH, ConfigError, load_config

APP = load_config(DEFAULT_CONFIG_PATH)
SIM_CFG = "experiments/configurations/baseline/baseline-001.yaml"


class Recorder:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.acked, self.unacked = 0, 0

    def publish(self, topic: str, payload: str) -> int:
        self.sent.append((topic, payload))
        return 0

    def close(self) -> None:
        pass


def cfg(tmp: Path, mode: str = "substitute", params: str = "{variant: constant, value_c: 4.0}", start: float = 600,
        dur: float = 600, run: str = "1h", eid: str = "s-001", scenario: str = "") -> ExperimentConfig:
    p = tmp / f"{eid}.yaml"
    p.write_text(f"""experiment_id: {eid}
simulation: {{config: {SIM_CFG}, seed: 1001, duration: {run}, speedup: 0}}
{scenario}attack:
  type: temperature_spoofing
  mode: {mode}
  start_offset_s: {start}
  duration_s: {dur}
  target_topics: [primary]
  params: {params}
  expected_effect: test
""", encoding="utf-8")
    return load_experiment(p)


def go(tmp: Path, c: ExperimentConfig, run_id: str | None = None) -> tuple[Any, Path, Recorder, Recorder]:
    sim, att = Recorder(), Recorder()
    d = prepare_run_dir(tmp / "out", run_id or c.experiment_id, overwrite=True)
    res = run_experiment(c, APP, d, sim, att, run_id=run_id)
    return res, d, sim, att


def records(d: Path) -> list[dict[str, Any]]:
    return [json.loads(l) for l in (d / "sent_messages.jsonl").read_text(encoding="utf-8").splitlines()]


def gt(d: Path) -> pd.DataFrame:
    return pd.read_csv(d / "ground_truth.csv").set_index("step")


# --- parameter validation ------------------------------------------------------------------------

@pytest.mark.parametrize("mode, params, match", [
    ("substitute", "{variant: banana}", "variant"),
    ("substitute", "{variant: constant}", "value_c"),
    ("substitute", "{variant: constant, value_c: .nan}", "value_c"),
    ("substitute", "{variant: offset}", "offset_c"),
    ("substitute", "{variant: drift, offset_c: 0}", "drift_c_per_h"),
    ("substitute", "{variant: constant, value_c: 4, noise_std_c: -1}", "noise_std_c"),
    ("substitute", "{variant: constant, value_c: 4, colour: red}", "unknown params"),
    ("substitute", "{variant: constant, value_c: 4, sequence: smart}", "inject mode"),
    ("inject", "{variant: offset, offset_c: -3}", "cannot\n? ?subscribe|only 'constant'"),
    ("inject", "{variant: constant, value_c: 4, sequence: clever}", "sequence"),
    ("inject", "{variant: constant, value_c: 4, device_id: ''}", "device_id"),
])
def test_invalid_params_rejected(tmp_path: Path, mode: str, params: str, match: str) -> None:
    with pytest.raises((ConfigError, ValueError), match=match):
        cfg(tmp_path, mode, params)


def test_only_primary_can_be_targeted(tmp_path: Path) -> None:
    c = cfg(tmp_path)
    import dataclasses
    with pytest.raises(ValueError, match="exactly"):
        create_attack(dataclasses.replace(c.attack, target_topics=("primary", "controller")))


# --- substitute variants -------------------------------------------------------------------------

def test_substitute_constant_replaces_only_primary_inside_window(tmp_path: Path) -> None:
    c = cfg(tmp_path, params="{variant: constant, value_c: -20.0}")
    res, d, sim, att = go(tmp_path, c)
    assert att.sent == []
    recs = records(d)
    prim = [r for r in recs if r["topic_name"] == "primary"]
    spoof = [r for r in prim if r["source"] == SOURCE_SUBSTITUTE]
    assert len(spoof) == 60 and all(r["payload"]["temperature_c"] == -20.0 for r in spoof)
    assert all(r["attack_active"] for r in spoof)
    assert all(r["source"] == SOURCE_SIMULATOR for r in prim if not r["attack_active"])
    # envelope is the device's: continuous sequence, device_id unchanged
    assert [r["payload"]["sequence"] for r in prim] == list(range(1, 361))
    assert {r["payload"]["device_id"] for r in prim} == {APP.device_id}
    # controller/energy never touched
    assert all(r["source"] == SOURCE_SIMULATOR for r in recs if r["topic_name"] != "primary")


def test_substitute_offset_is_exact_relative_to_device_reading(tmp_path: Path) -> None:
    c = cfg(tmp_path, params="{variant: offset, offset_c: -3.0}")
    _, d, _, _ = go(tmp_path, c)
    for r in records(d):
        if r["source"] == SOURCE_SUBSTITUTE:
            assert r["payload"]["temperature_c"] == pytest.approx(r["original_values"]["temperature_c"] - 3.0, abs=1e-9)


def test_drift_grows_linearly_from_attack_start(tmp_path: Path) -> None:
    c = cfg(tmp_path, params="{variant: drift, drift_c_per_h: -6.0}", start=600, dur=1800)
    _, d, _, _ = go(tmp_path, c)
    spoof = [r for r in records(d) if r["source"] == SOURCE_SUBSTITUTE]
    t0 = spoof[0]["sim_time_s"]
    for r in spoof:
        expected = r["original_values"]["temperature_c"] - 6.0 * (r["sim_time_s"] - t0) / 3600
        assert r["payload"]["temperature_c"] == pytest.approx(expected, abs=1.5e-3)
    diff_end = spoof[-1]["original_values"]["temperature_c"] - spoof[-1]["payload"]["temperature_c"]
    assert diff_end == pytest.approx(6.0 * 1790 / 3600, abs=2e-3)


def test_ground_truth_never_changed_by_spoofing(tmp_path: Path) -> None:
    c = cfg(tmp_path, params="{variant: constant, value_c: 40.0}")
    _, d1, _, _ = go(tmp_path, c)
    actual = lambda d: gt(d).drop(columns=["wall_time"]).filter(regex="^(?!reported_)")
    c0 = cfg(tmp_path, params="{variant: offset, offset_c: 0.0}", eid="s-002")
    _, d2, _, _ = go(tmp_path, c0)
    pd.testing.assert_frame_equal(actual(d1), actual(d2))
    assert (gt(d1)["reported_temperature_c"] != gt(d2)["reported_temperature_c"]).sum() == 60  # only the window


# --- inject: identity and sequence strategies ----------------------------------------------------

def _inject(tmp: Path, seq: str, extra: str = "") -> tuple[list[dict[str, Any]], list[dict[str, Any]], Recorder]:
    c = cfg(tmp, "inject", f"{{variant: constant, value_c: 4.0, sequence: {seq}{extra}}}", eid=f"i-{seq}")
    _, d, sim, att = go(tmp, c)
    recs = records(d)
    return ([r for r in recs if r["source"] == SOURCE_INJECT],
            [r for r in recs if r["source"] == SOURCE_SIMULATOR and r["topic_name"] == "primary"], att)


def test_inject_naive_sequence_is_own_counter(tmp_path: Path) -> None:
    fake, legit, att = _inject(tmp_path, "naive")
    assert len(fake) == 60 == len(att.sent)
    assert [r["payload"]["sequence"] for r in fake] == list(range(1, 61))
    assert [r["payload"]["sequence"] for r in legit] == list(range(1, 361))  # device unaffected
    assert {r["payload"]["device_id"] for r in fake} == {APP.device_id}       # copied id
    assert {r["payload"]["run_id"] for r in fake} == {"i-naive"}
    assert all(r["payload"]["temperature_c"] == 4.0 for r in fake)


def test_inject_smart_sequence_duplicates_the_legit_number_of_the_same_step(tmp_path: Path) -> None:
    fake, legit, _ = _inject(tmp_path, "smart")
    seq_by_step = {r["step"]: r["payload"]["sequence"] for r in legit}
    assert len(fake) == 60
    assert all(r["payload"]["sequence"] == seq_by_step[r["step"]] for r in fake)
    assert all(r["payload"]["sim_time_s"] == r["sim_time_s"] for r in fake)


def test_inject_payload_is_schema_valid_and_has_no_extra_fields(tmp_path: Path) -> None:
    from shared.message_schemas import MessageValidator
    fake, _, att = _inject(tmp_path, "smart", ", device_id: copy")
    v = MessageValidator(APP)
    keys = {"device_id", "run_id", "sequence", "timestamp", "sim_time_s", "temperature_c"}
    assert all(set(r["payload"]) == keys for r in fake)
    for topic, raw in att.sent:  # the exact bytes the attacker published
        assert topic == APP.topics["primary"]
        res = v.validate(topic, raw.encode("utf-8"))
        assert res.valid, res.reason


def test_noise_is_seeded_and_reproducible(tmp_path: Path) -> None:
    c = cfg(tmp_path, params="{variant: constant, value_c: 4.0, noise_std_c: 0.1}")
    vals = []
    for i in range(2):
        _, d, _, _ = go(tmp_path / str(i), c)
        vals.append([r["payload"]["temperature_c"] for r in records(d) if r["source"] == SOURCE_SUBSTITUTE])
    assert vals[0] == vals[1] and len(set(vals[0])) > 10
    assert all(3.5 < v < 4.5 for v in vals[0])


# --- scenario fault (physical event via override hook) -------------------------------------------

FAULT = """scenario:
  faults:
    - type: forced_defrost
      start_offset_s: 1200
      duration_s: 3000
      description: heater stuck on (test)
"""


def test_scenario_fault_raises_true_temperature_and_is_labelled(tmp_path: Path) -> None:
    c = cfg(tmp_path, params="{variant: constant, value_c: 4.0}", start=600, dur=4800, run="2h", scenario=FAULT)
    assert [f.type for f in c.faults] == ["forced_defrost"]
    _, d, _, _ = go(tmp_path, c)
    g = gt(d)
    forced = g[g["defrost_source"].astype(str).str.contains("forced")]
    assert len(forced) >= 290 and forced["true_temperature_c"].max() > 8.0
    rows = list(csv.DictReader((d / "labels.csv").open(encoding="utf-8")))
    assert [r["label"] for r in rows] == ["attack", "scenario_fault"]
    assert int(rows[1]["attacked_steps"]) == len(forced)
    e = effect(d)
    assert e["minutes_true_above_limit_hidden_on_primary"] > 0
    assert e["minutes_true_above_limit_hidden_on_primary"] == e["minutes_true_above_limit_in_window"]


@pytest.mark.parametrize("scenario, match", [
    ("scenario:\n  faults:\n    - {type: compressor_explodes, start_offset_s: 1, duration_s: 1, description: x}\n", "type"),
    ("scenario:\n  faults:\n    - {type: forced_defrost, start_offset_s: 1, duration_s: 1}\n", "description"),
    ("scenario:\n  faults:\n    - {type: forced_defrost, start_offset_s: 99999, duration_s: 1, description: x}\n",
     "after the run"),
    ("scenario: [1]\n", "mapping"),
])
def test_invalid_scenario_rejected(tmp_path: Path, scenario: str, match: str) -> None:
    with pytest.raises(ConfigError, match=match):
        cfg(tmp_path, scenario=scenario)


# --- verification helpers ------------------------------------------------------------------------

def test_effect_offset_error_is_offset_plus_sensor_noise(tmp_path: Path) -> None:
    c = cfg(tmp_path, params="{variant: offset, offset_c: -3.0}", dur=1800)
    _, d, _, _ = go(tmp_path, c)
    (d / "metadata.json").write_text(json.dumps({"simulation": {"dt_s": 10}}), encoding="utf-8")
    e = effect(d)
    assert e["spoofed_messages_sent"] == 180
    assert 2.6 < e["abs_reported_minus_true_c"]["mean"] < 3.4
    assert e["abs_legit_minus_true_outside_window_c"]["mean"] < 0.2


def test_repeat_with_other_run_id_is_identical_and_tamper_is_detected(tmp_path: Path) -> None:
    c = cfg(tmp_path, "inject", "{variant: constant, value_c: 4.0, noise_std_c: 0.1, sequence: smart}")
    _, a, _, _ = go(tmp_path, c)
    _, b, _, _ = go(tmp_path, c, run_id="s-001.r2")
    assert {r["payload"]["run_id"] for r in records(b) if r["published"]} == {"s-001.r2"}
    ok, lines = compare(a, b)
    assert ok, lines
    t = tmp_path / "tampered"
    shutil.copytree(b, t)
    recs = records(t)
    i = next(i for i, r in enumerate(recs) if r["source"] == SOURCE_INJECT)
    recs[i]["payload"]["temperature_c"] += 0.001
    (t / "sent_messages.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    ok, lines = compare(a, t)
    assert not ok and any("sent_messages DIFFERENT" in l for l in lines)


def test_registered_spoofing_experiments_are_valid() -> None:
    ids = sorted(p.stem for p in EXPERIMENTS_DIR.glob("spoof-*.yaml"))
    assert len(ids) == 8
    for eid in ids:
        c = load_experiment(EXPERIMENTS_DIR / f"{eid}.yaml")
        assert c.attack.type == "temperature_spoofing" and c.params.seed == 1001
    assert load_experiment(EXPERIMENTS_DIR / "spoof-hide-fault-sub.yaml").faults
