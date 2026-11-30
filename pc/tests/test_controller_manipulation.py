"""Task 2.4: controller-state manipulation (actual forced defrost + manipulated controller/energy reports)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from pc.attacks.attack_runner import main as runner_main
from pc.attacks.attack_runner import run_experiment
from pc.attacks.base import Attack, PhysicalOverride
from pc.attacks.compare_runs import compare
from pc.attacks.experiment import EXPERIMENTS_DIR, ExperimentConfig, load_experiment
from pc.attacks.verify_controller import offline_analysis
from pc.analysis.plot_attack import plot
from pc.simulation.run_simulator import prepare_run_dir
from pc.tools.compare_ground_truth import compare_ground_truth
from shared.config_loader import DEFAULT_CONFIG_PATH, ConfigError, load_config

APP = load_config(DEFAULT_CONFIG_PATH)
SIM_CFG = "experiments/configurations/baseline/baseline-001.yaml"
START, DUR = 3600, 1800  # window 1:00-1:30 in a 2 h run


class Recorder:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.acked, self.unacked = 0, 0

    def publish(self, topic: str, payload: str) -> int:
        self.sent.append((topic, payload))
        return 0

    def close(self) -> None:
        pass


def write_cfg(tmp: Path, params: str, targets: str = "[controller]", eid: str = "c-001", mode: str = "substitute",
              typ: str = "controller_manipulation") -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    p = tmp / f"{eid}.yaml"
    p.write_text(f"""experiment_id: {eid}
simulation: {{config: {SIM_CFG}, seed: 1001, duration: 2h, speedup: 0}}
attack:
  type: {typ}
  mode: {mode}
  start_offset_s: {START}
  duration_s: {DUR}
  target_topics: {targets}
  params: {params}
  expected_effect: test
""", encoding="utf-8")
    return p


HONEST = "{report: normal_cooling, energy: honest}"
FAKE = "{report: normal_cooling, energy: falsified, compressor_power_w: 105.0, idle_power_w: 5.0}"
FREEZE = "{report: freeze, energy: honest}"


def go(tmp: Path, params: str, targets: str = "[controller]", run_id: str | None = None) -> Path:
    c = load_experiment(write_cfg(tmp, params, targets))
    d = prepare_run_dir(tmp / "out", run_id or c.experiment_id, overwrite=True)
    run_experiment(c, APP, d, Recorder(), Recorder(), run_id=run_id)
    return d


def gt(d: Path) -> pd.DataFrame:
    return pd.read_csv(d / "ground_truth.csv").set_index("step")


def window(g: pd.DataFrame) -> pd.DataFrame:
    return g[(g["sim_time_s"] >= START) & (g["sim_time_s"] < START + DUR)]


# --- validation -----------------------------------------------------------------------------------

@pytest.mark.parametrize("params, targets, mode, match", [
    ("{report: lie, energy: honest}", "[controller]", "substitute", "report"),
    ("{report: freeze, energy: maybe}", "[controller]", "substitute", "energy"),
    ("{report: freeze, energy: falsified}", "[controller, energy]", "substitute", "compressor_power_w"),
    ("{report: freeze, energy: falsified, compressor_power_w: -1, idle_power_w: 5}", "[controller, energy]",
     "substitute", "compressor_power_w"),
    ("{report: freeze, energy: honest, idle_power_w: 5}", "[controller]", "substitute", "only apply"),
    (HONEST, "[controller, energy]", "substitute", "target_topics must be"),
    (FAKE, "[controller]", "substitute", "target_topics must be"),
    (HONEST, "[primary, controller]", "substitute", "target_topics must be"),
    (HONEST, "[controller]", "inject", "substitute"),
])
def test_invalid_configs(tmp_path: Path, params: str, targets: str, mode: str, match: str) -> None:
    with pytest.raises((ConfigError, ValueError), match=match):
        load_experiment(write_cfg(tmp_path, params, targets, mode=mode))


def test_overrides_refused_unless_attack_declares_ground_truth_change(tmp_path: Path) -> None:
    class Sneaky(Attack):
        type_name = "controller_manipulation"
        threat_scenario = "test"

        @classmethod
        def validate_params(cls, params: Any) -> None:
            pass

        def physical_overrides(self, dt_s: float) -> list[PhysicalOverride]:
            return [PhysicalOverride("forced_defrost", 0, 60)]

    c = load_experiment(write_cfg(tmp_path, HONEST))
    d = prepare_run_dir(tmp_path / "out", "x", overwrite=True)
    with pytest.raises(ValueError, match="modifies_ground_truth"):
        run_experiment(c, APP, d, Recorder(), Recorder(), Sneaky(c.attack))
    with pytest.raises(ValueError, match="unknown override"):
        PhysicalOverride("open_door", 0, 60)


# --- actual side -----------------------------------------------------------------------------------

def test_actual_forced_defrost_exactly_in_attack_window_and_temperature_rises(tmp_path: Path) -> None:
    d = go(tmp_path, HONEST)
    g, w = gt(d), window(gt(d))
    forced = g["defrost_source"].fillna("").astype(str).str.contains("forced")
    assert list(forced[forced].index) == list(w.index)  # same rows as the manipulated reports
    assert set(w["compressor_actual"]) == {0} and set(w["defrost_actual"]) == {1} and set(w["power_w"]) == {305.0}
    assert w["true_temperature_c"].iloc[-1] - w["true_temperature_c"].iloc[0] > 4.0
    labels = pd.read_csv(d / "labels.csv")
    ovr = labels[labels["label"] == "ground_truth_override"].iloc[0]
    att = labels[labels["label"] == "attack"].iloc[0]
    assert (ovr["first_attacked_step"], ovr["last_attacked_step"]) == (att["first_attacked_step"], att["last_attacked_step"])


def test_ground_truth_differs_from_baseline_only_through_the_override(tmp_path: Path) -> None:
    d = go(tmp_path, HONEST)
    n = load_experiment(write_cfg(tmp_path, "{}", "[primary, controller, energy]", eid="n-001", mode="inject",
                                  typ="null_attack"))
    dn = prepare_run_dir(tmp_path / "out", "n-001", overwrite=True)
    run_experiment(n, APP, dn, Recorder(), Recorder())
    a, b = gt(d), gt(dn)
    first = window(a).index[0]
    cols = ["true_temperature_c", "compressor_actual", "defrost_actual", "power_w"]
    pd.testing.assert_frame_equal(a.loc[: first - 1, cols], b.loc[: first - 1, cols])  # identical before the attack
    assert not a.loc[first:, cols].equals(b.loc[first:, cols])
    ok, _ = compare_ground_truth(dn, d)
    assert not ok


# --- reported side ---------------------------------------------------------------------------------

def test_normal_cooling_report_with_honest_energy(tmp_path: Path) -> None:
    g = gt(go(tmp_path, HONEST))
    w, out = window(g), g.drop(index=window(g).index)
    assert set(w["reported_compressor"]) == {1} and set(w["reported_defrost"]) == {0}
    assert (w["reported_power_w"] == w["power_w"]).all()  # energy honest: shows the heater
    for a, r in [("compressor_actual", "reported_compressor"), ("defrost_actual", "reported_defrost"),
                 ("power_w", "reported_power_w"), ("energy_wh_cumulative", "reported_energy_wh_cumulative")]:
        assert (out[a].round(4) == out[r].round(4)).all(), a  # untouched outside the window
    assert (g["reported_temperature_c"] == g["measured_temperature_c"].round(3)).all()  # primary honest


def test_falsified_energy_matches_reported_compressor_and_jumps_after(tmp_path: Path) -> None:
    g = gt(go(tmp_path, FAKE, "[controller, energy]"))
    w = window(g)
    assert set(w["reported_power_w"]) == {105.0} and set(w["power_w"]) == {305.0}
    inc = w["reported_energy_wh_cumulative"].diff().dropna()
    assert (inc - 105.0 * 10 / 3600).abs().max() <= 1.01e-4  # 105 W per 10 s step (values rounded to 4 dp)
    hidden = w["energy_wh_cumulative"].iloc[-1] - w["reported_energy_wh_cumulative"].iloc[-1]
    assert hidden == pytest.approx(200.0 * DUR / 3600, abs=0.01)
    after = w.index[-1] + 1
    assert g.at[after, "reported_energy_wh_cumulative"] == pytest.approx(g.at[after, "energy_wh_cumulative"], abs=1e-3)


def test_freeze_repeats_last_legitimate_report(tmp_path: Path) -> None:
    d = go(tmp_path, FREEZE)
    g = gt(d)
    w = window(g)
    before = g.loc[w.index[0] - 1]
    assert set(w["reported_compressor"]) == {int(before["reported_compressor"])}
    assert set(w["reported_defrost"]) == {int(before["reported_defrost"])} == {0}
    sent = [json.loads(l) for l in (d / "sent_messages.jsonl").read_text(encoding="utf-8").splitlines()]
    ctl = [r for r in sent if r["topic_name"] == "controller" and r["attack_active"]]
    assert all(r["source"] == "attacker_substitute" for r in ctl)
    assert [r["payload"]["sequence"] for r in sent if r["topic_name"] == "controller"] == list(range(1, 721))


def test_ground_truth_has_actual_and_reported_side_by_side_with_lf(tmp_path: Path) -> None:
    d = go(tmp_path, HONEST)
    raw = (d / "ground_truth.csv").read_bytes()
    assert b"\r\n" not in raw
    head = raw.split(b"\n", 1)[0].decode().split(",")
    for c in ["compressor_actual", "reported_compressor", "defrost_actual", "reported_defrost", "power_w",
              "reported_power_w", "energy_wh_cumulative", "reported_energy_wh_cumulative", "true_temperature_c",
              "reported_temperature_c"]:
        assert c in head


# --- metadata, analysis, plot, reproducibility -----------------------------------------------------

def test_metadata_marks_ground_truth_modified_only_for_this_attack(tmp_path: Path) -> None:
    out = tmp_path / "runs"
    for eid, params, targets, typ, mode in [("c-meta", HONEST, "[controller]", "controller_manipulation", "substitute"),
                                            ("n-meta", "{}", "[primary]", "null_attack", "inject")]:
        p = write_cfg(tmp_path, params, targets, eid=eid, typ=typ, mode=mode)
        assert runner_main([str(p), "--no-mqtt", "--out-root", str(out), "--log-level", "WARNING"]) == 0
    m = json.loads((out / "c-meta" / "metadata.json").read_text(encoding="utf-8"))
    assert m["ground_truth_modified"] is True
    assert "force" in m["ground_truth_modification"]["reason"]
    assert m["ground_truth_modification"]["overrides"] == [{"kind": "forced_defrost", "start_s": START - 10,
                                                             "duration_s": DUR}]
    n = json.loads((out / "n-meta" / "metadata.json").read_text(encoding="utf-8"))
    assert n["ground_truth_modified"] is False and n["ground_truth_modification"] is None


def test_offline_analysis_and_plot(tmp_path: Path) -> None:
    d = go(tmp_path, FAKE, "[controller, energy]")
    a = offline_analysis(d)
    assert a["ground_truth_override"]["forced_steps_equal_attacked_steps"]
    m = a["actual_vs_reported"]
    assert m["compressor"]["steps_in_window_mismatched"] == m["defrost"]["steps_in_window_mismatched"] == 180
    assert sum(v["steps_outside_window_mismatched"] for v in m.values()) == 0
    assert a["primary_reported_equals_measured"]
    assert a["energy"]["hidden_wh_at_window_end"] == pytest.approx(100.0, abs=0.01)
    png = plot(d)
    assert png.exists() and png.stat().st_size > 20_000


@pytest.mark.parametrize("params, targets", [(HONEST, "[controller]"), (FAKE, "[controller, energy]"),
                                             (FREEZE, "[controller]")])
def test_reproducible(tmp_path: Path, params: str, targets: str) -> None:
    a = go(tmp_path / "a", params, targets)
    b = go(tmp_path / "b", params, targets, run_id="c-001.r2")
    ok, lines = compare(a, b)
    assert ok, lines


def test_registered_controller_experiments_are_valid() -> None:
    ids = sorted(p.stem for p in EXPERIMENTS_DIR.glob("ctrl-*.yaml"))
    assert ids == ["ctrl-cool-energy-fake", "ctrl-cool-energy-honest", "ctrl-freeze-energy-fake",
                   "ctrl-freeze-energy-honest"]
    for eid in ids:
        c = load_experiment(EXPERIMENTS_DIR / f"{eid}.yaml")
        assert c.attack.type == "controller_manipulation" and c.params.seed == 1001
