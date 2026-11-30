"""Load one run folder (ground truth + what the Pi received) for analysis.

Ground truth (ground_truth.csv) and received data (received_*.csv) stay in SEPARATE frames.
They are only compared, never merged into one dataset.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from shared.config_loader import REPO_ROOT

DEFAULT_INDEX = REPO_ROOT / "datasets" / "baseline" / "index.csv"
RECEIVED_FILES = {
    "primary": "received_primary_temperature.csv",
    "controller": "received_controller_telemetry.csv",
    "energy": "received_energy.csv",
}


@dataclass
class RunData:
    run_dir: Path
    run_id: str
    meta: dict[str, Any]
    params: dict[str, Any]
    ground_truth: pd.DataFrame
    received: dict[str, pd.DataFrame]
    invalid: pd.DataFrame
    clock: dict[str, Any] | None
    split: str | None = None

    @property
    def dt_s(self) -> float:
        return float(self.params["dt_s"])

    @property
    def clock_offset_s(self) -> float | None:
        """Mean Pi-minus-PC clock offset of the before/after measurements."""
        if not self.clock:
            return None
        vals = [self.clock[k]["offset_pi_minus_pc_s"] for k in ("before", "after") if k in self.clock]
        return sum(vals) / len(vals) if vals else None


def _times(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True, format="ISO8601")


def load_run(run_dir: Path | str, split: str | None = None) -> RunData:
    d = Path(run_dir)
    meta = json.loads((d / "run_metadata.json").read_text(encoding="utf-8"))
    params = json.loads((d / "config" / "params_resolved.json").read_text(encoding="utf-8"))
    gt = pd.read_csv(d / "ground_truth.csv")
    received: dict[str, pd.DataFrame] = {}
    for key, name in RECEIVED_FILES.items():
        df = pd.read_csv(d / name)
        df["receive_dt"] = _times(df["receive_time"])
        df["timestamp_dt"] = _times(df["timestamp"])
        received[key] = df
    inv_path = d / "received_invalid_messages.csv"
    invalid = pd.read_csv(inv_path) if inv_path.exists() else pd.DataFrame()
    clock_path = d / "clock_offset.json"
    clock = json.loads(clock_path.read_text(encoding="utf-8")) if clock_path.exists() else None
    return RunData(d, meta["run_id"], meta, params, gt, received, invalid, clock, split)


def read_index(path: Path = DEFAULT_INDEX) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def load_indexed_runs(index: Path = DEFAULT_INDEX, split: str | None = None,
                      root: Path | None = None) -> list[RunData]:
    root = root or index.parent
    rows = [r for r in read_index(index) if split is None or r["split"] == split]
    return [load_run(root / r["run_id"], r["split"]) for r in rows]
