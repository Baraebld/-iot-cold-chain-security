"""Task 3.4: short-cycling compressor fault override (simulator) and its ground-truth labelling."""

from __future__ import annotations

import csv
import dataclasses
from pathlib import Path

import pandas as pd
import pytest

from pc.attacks.attack_runner import run_experiment
from pc.attacks.experiment import EXPERIMENTS_DIR, load_experiment
from pc.simulation.compressor import Controller
from pc.simulation.params import DefrostParams, ThermostatParams
from pc.simulation.run_simulator import prepare_run_dir
from shared.config_loader import DEFAULT_CONFIG_PATH, ConfigError, load_config

APP = load_config(DEFAULT_CONFIG_PATH)


class Recorder:
    def __init__(self) -> None:
        self.n = 0

    def publish(self, topic: str, payload: str) -> int:
        self.n += 1
        return 0

    def close(self) -> None:
        pass


def _controller() -> Controller:
    th = ThermostatParams(setpoint_c=4.0, hysteresis_band_c=1.0, min_on_s=180, min_off_s=300,
                          initial_compressor_on=False)
    return Controller(th, DefrostParams(enabled=False, interval_s=28800, duration_s=1200, first_offset_s=21600))


def test_short_cycle_bypasses_thermostat_and_protection_only_in_window() -> None:
    c = _controller()
    c.force_short_cycle(start_s=1000, duration_s=600, on_s=60, off_s=60)
    states, faults = [], []
    for k in range(0, 200):
        out = c.update(k * 10.0, 4.0)        # 4.0 C: inside the band, a healthy thermostat never switches
        states.append(int(out.compressor_on))
        faults.append(c.fault_active)
    inside = states[100:160]
    assert inside == ([1] * 6 + [0] * 6) * 5             # ON 60 s / OFF 60 s although min ON/OFF are 180/300 s
    assert set(states[:100]) == {0} and faults[:100] == [None] * 100
    assert faults[100:160] == ["short_cycle"] * 60 and set(faults[160:]) == {None}
    assert c.overrides_active


def test_short_cycle_rejects_bad_values() -> None:
    with pytest.raises(ValueError):
        _controller().force_short_cycle(0, 600, 0, 60)


def test_fault_experiment_labels_actual_steps_and_ground_truth(tmp_path: Path) -> None:
    c = load_experiment(EXPERIMENTS_DIR / "fault-shortcycle-fast-001.yaml")
    c = dataclasses.replace(c, duration_s=4 * 3600.0, speedup=0.0)
    d = prepare_run_dir(tmp_path, "fault-test", overwrite=False)
    run_experiment(c, APP, d, Recorder(), Recorder(), run_id="fault-test")
    rows = list(csv.DictReader((d / "labels.csv").open(encoding="utf-8")))
    fault = [r for r in rows if r["label"] == "scenario_fault"]
    assert len(fault) == 1 and fault[0]["attack_type"] == "short_cycle"
    assert int(fault[0]["first_attacked_step"]) == 721 and int(fault[0]["attacked_steps"]) == 360
    assert float(fault[0]["start_sim_s"]) == 7200.0 and float(fault[0]["end_sim_s"]) == 10800.0
    g = pd.read_csv(d / "ground_truth.csv").set_index("step")
    comp = g.loc[721:1080, "compressor_actual"]
    assert int((comp.diff().abs() == 1).sum()) == 59          # 60 segments of 60 s in the hour
    # honest reports: the abnormal cycle is visible in the telemetry
    assert (g["reported_compressor"] == g["compressor_actual"]).all()


@pytest.mark.parametrize("fault, match", [
    ("{type: short_cycle, start_offset_s: 1, duration_s: 60, description: x}", "on_s"),
    ("{type: short_cycle, start_offset_s: 1, duration_s: 60, on_s: 60, off_s: 0, description: x}", "off_s"),
    ("{type: forced_defrost, start_offset_s: 1, duration_s: 60, on_s: 60, description: x}", "only apply"),
])
def test_invalid_short_cycle_rejected(tmp_path: Path, fault: str, match: str) -> None:
    src = (EXPERIMENTS_DIR / "fault-shortcycle-fast-001.yaml").read_text(encoding="utf-8")
    head, tail = src.split("scenario:", 1)
    tail = tail.split("attack:", 1)[1]
    p = tmp_path / "fault-shortcycle-fast-001.yaml"
    p.write_text(head + f"scenario:\n  faults:\n    - {fault}\nattack:" + tail, encoding="utf-8")
    with pytest.raises(ConfigError, match=match):
        load_experiment(p)
