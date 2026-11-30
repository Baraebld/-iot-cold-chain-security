from __future__ import annotations

from pathlib import Path

import pytest

from pc.tools.run_baseline import DEFAULT_INDEX, load_index
from shared.config_loader import REPO_ROOT, ConfigError


def test_registered_index_is_consistent_with_configs() -> None:
    runs = load_index(DEFAULT_INDEX)
    assert len(runs) >= 5
    assert {r.split for r in runs} == {"development", "evaluation"}
    assert len({r.seed for r in runs}) == len(runs)  # all seeds differ
    assert any(r.duration == "7d" for r in runs)


def _index(tmp_path: Path, seed: int, split: str = "development") -> Path:
    p = tmp_path / "index.csv"
    p.write_text("run_id,split,config,duration,speedup,seed,initial_temperature_c,ambient_temperature_c,description\n"
                 f"x-1,{split},experiments/configurations/baseline/baseline-001.yaml,1h,10,{seed},6.0,22.0,t\n",
                 encoding="utf-8")
    return p


def test_index_mismatch_with_config_is_refused(tmp_path: Path) -> None:
    assert load_index(_index(tmp_path, 1001), REPO_ROOT)[0].seed == 1001
    with pytest.raises(ConfigError, match="!= config"):
        load_index(_index(tmp_path, 9999), REPO_ROOT)
    with pytest.raises(ConfigError, match="split"):
        load_index(_index(tmp_path, 1001, split="tuning"), REPO_ROOT)
