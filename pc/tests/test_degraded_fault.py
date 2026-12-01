"""Task 3.5: degraded-compressor fault override (simulator) and its ground-truth labelling."""

from __future__ import annotations

import csv
import dataclasses
from pathlib import Path

import pandas as pd
import pytest

from pc.attacks.attack_runner import run_experiment
from pc.attacks.experiment import EXPERIMENTS_DIR, load_experiment
from pc.simulation.refrigerator import Refrigerator
from pc.simulation.run_simulator import prepare_run_dir
from shared.config_loader import DEFAULT_CONFIG_PATH, ConfigError, load_config

APP = load_config(DEFAULT_CONFIG_PATH)
CFG = load_experiment(EXPERIMENTS_DIR / "energy-degraded-001.yaml")
EDGE = EXPERIMENTS_DIR.parent / "edge"   # Task 3.6 integration runs (not part of the attack dataset)


class Recorder:
    def publish(self, topic: str, payload: str) -> int:
        return 0

    def close(self) -> None:
        pass


def frame(f: Refrigerator, hours: float) -> pd.DataFrame:
    return pd.DataFrame([s.to_dict() for s in f.run(int(hours * 360))]).set_index("sim_time_s")


def test_degraded_compressor_changes_power_and_cooling_only_in_window() -> None:
    healthy = frame(Refrigerator(CFG.params), 8)
    f = Refrigerator(CFG.params)
    f.force_degraded_compressor(2 * 3600, 4 * 3600, power_factor=1.15, cooling_factor=0.6)
    sick = frame(f, 8)
    before = sick.index <= 2 * 3600
    pd.testing.assert_frame_equal(sick[before], healthy[before])            # identical before the fault
    inside = (sick.index > 2 * 3600) & (sick.index <= 6 * 3600)
    on = sick[inside & (sick["compressor_actual"] == 1)]
    assert set(on["power_w"]) == {5.0 + 115.0}                               # 115 W compressor + 5 W standby
    assert set(sick[inside & (sick["compressor_actual"] == 0)]["power_w"]) <= {5.0, 305.0}
    # energy integration of the simulator: dE = P * dt / 3600 exactly
    de = sick["energy_wh_cumulative"].diff().dropna()
    assert (de - sick["power_w"].iloc[1:] * 10 / 3600).abs().max() < 1e-9
    # less cooling -> longer ON share and more energy
    duty = lambda g: g["compressor_actual"].mean()  # noqa: E731
    assert duty(sick[inside]) > 1.4 * duty(healthy[inside])
    e = lambda g: g["energy_wh_step"][inside].sum()  # noqa: E731
    assert e(sick) > 1.5 * e(healthy)


def test_fault_experiment_labels_actual_steps(tmp_path: Path) -> None:
    c = dataclasses.replace(CFG, duration_s=6 * 3600.0, speedup=0.0)
    d = prepare_run_dir(tmp_path, "deg-test", overwrite=False)
    run_experiment(c, APP, d, Recorder(), Recorder(), run_id="deg-test")
    rows = [r for r in csv.DictReader((d / "labels.csv").open(encoding="utf-8")) if r["label"] == "scenario_fault"]
    assert len(rows) == 1 and rows[0]["attack_type"] == "degraded_compressor"
    assert int(rows[0]["first_attacked_step"]) == 1441 and int(rows[0]["last_attacked_step"]) == 2160
    g = pd.read_csv(d / "ground_truth.csv").set_index("step")
    assert (g["reported_power_w"] == g["power_w"]).all()                    # honest reports


@pytest.mark.parametrize("extra, match", [("power_factor: 1.2", "cooling_factor"),
                                          ("power_factor: 1.2, cooling_factor: 1.5", "<= 1"),
                                          ("cooling_factor: 0.5", "power_factor")])
def test_invalid_degraded_fault_rejected(tmp_path: Path, extra: str, match: str) -> None:
    src = (EXPERIMENTS_DIR / "energy-degraded-001.yaml").read_text(encoding="utf-8")
    head, tail = src.split("scenario:", 1)
    tail = tail.split("attack:", 1)[1]
    p = tmp_path / "energy-degraded-001.yaml"
    p.write_text(head + "scenario:\n  faults:\n    - {type: degraded_compressor, start_offset_s: 1, duration_s: 60, "
                 f"{extra}, description: x}}\nattack:" + tail, encoding="utf-8")
    with pytest.raises(ConfigError, match=match):
        load_experiment(p)


# --- Task 3.6: reference-coupled attack experiments ----------------------------------------------

def test_reference_coupled_experiment_config(tmp_path: Path) -> None:
    c = load_experiment(EDGE / "live-ref-edge-spoof-001.yaml")
    assert c.sim_mode == "reference-coupled" and c.speedup == 1 and c.coupling["window_s"] == 60.0
    assert load_experiment(EDGE / "edge-replay-001.yaml").sim_mode == "standalone"
    src = (EDGE / "live-ref-edge-spoof-001.yaml").read_text(encoding="utf-8")
    for old, new, match in [("speedup: 1\n", "speedup: 1000\n", "real time"),
                            ("mode: reference-coupled", "mode: coupled", "simulation.mode"),
                            ("max_age_s: 30,", "max_age_s: 30, foo: 1,", "only window_s")]:
        p = tmp_path / "live-ref-edge-spoof-001.yaml"
        p.write_text(src.replace(old, new, 1), encoding="utf-8")
        with pytest.raises(ConfigError, match=match):
            load_experiment(p)


def test_runner_uses_injected_fridge_and_on_step(tmp_path: Path) -> None:
    c = dataclasses.replace(load_experiment(EDGE / "edge-ctrl-001.yaml"), duration_s=600.0, speedup=0.0)
    d = prepare_run_dir(tmp_path, "inj", overwrite=False)
    seen: list[int] = []
    fridge = Refrigerator(c.params)
    run_experiment(c, APP, d, Recorder(), Recorder(), run_id="inj", fridge=fridge,
                   on_step=lambda s, wall: seen.append(s.step))
    assert seen == list(range(1, 61)) and fridge.step().step == 61
