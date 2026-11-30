from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from pc.analysis.baseline_stats import compute, plot_distributions, segments, summary_markdown
from pc.analysis.plot_run import plot_run
from pc.analysis.run_data import load_run
from pc.tests.run_fixtures import make_run
from pc.tests.sim_helpers import default_params


@pytest.fixture(scope="module")
def two_day_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_run(tmp_path_factory.mktemp("s"), duration_s=48 * 3600)


def test_segments() -> None:
    assert segments(np.array([0, 0, 1, 1, 1, 0])) == [(0, 0, 2), (1, 2, 5), (0, 5, 6)]
    assert segments(np.array([])) == []


def test_stats_match_model_design(two_day_run: Path) -> None:
    s, per = compute([load_run(two_day_run, "development")])
    c, d = s["compressor"], s["defrost"]
    # defrost: every 8 h for 20 min, first at 6 h -> 6 events in 48 h
    assert d["events"] == 6 and d["start_times_s"][:2] == [21600.0, 50400.0]
    assert d["duration_s"]["min"] == d["duration_s"]["max"] == 1200
    assert d["interval_between_starts_s"]["mean"] == 28800
    # normal cycles respect min ON/OFF and are ~15 min ON / ~27 min OFF (docs/simulation_model.md)
    assert c["on_duration_s"]["normal_cycle"]["min"] >= 180 and c["off_duration_s"]["normal_cycle"]["min"] >= 300
    assert 10 * 60 < c["on_duration_s"]["normal_cycle"]["mean"] < 20 * 60
    assert c["on_duration_s"]["post_defrost_recovery"]["mean"] > c["on_duration_s"]["normal_cycle"]["mean"]
    assert 0.3 < c["duty_cycle_overall_steady"] < 0.45
    assert [x["power_w"] for x in s["power"]["levels"]] == [5.0, 105.0, 305.0]
    assert len(s["energy"]["daily_energy_wh"]) == 2 and s["energy"]["daily_energy_wh_excluding_startup_day"]["n"] == 1
    r = s["temperature"]["rate_of_change_10min_k_per_h"]
    assert r["compressor_on"]["mean"] < 0 < r["compressor_off"]["mean"] < r["defrost"]["mean"]
    assert abs(s["ground_truth"]["measurement_noise_c"]["std"] - 0.1) < 0.01
    json.dumps(s)  # serialisable
    assert "compressor ON, normal cycle" in summary_markdown(s)
    assert plot_distributions(s, per, two_day_run / "fig").exists()


def test_refuses_runs_with_different_control_parameters(two_day_run: Path, tmp_path: Path) -> None:
    p = default_params()
    other = make_run(tmp_path, "fx-002", duration_s=6 * 3600,
                     params=replace(p, thermostat=replace(p.thermostat, setpoint_c=3.0)))
    with pytest.raises(ValueError, match="thermostat parameters differ"):
        compute([load_run(two_day_run), load_run(other)])


def test_plot_run_writes_png(two_day_run: Path) -> None:
    out = plot_run(load_run(two_day_run, "development"), two_day_run / "plots")
    assert out.exists() and out.stat().st_size > 50_000
