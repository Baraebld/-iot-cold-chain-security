"""Detector registry and detection config (raspberry_pi/config/detection.yaml; Task 3.1, moved in Task 3.3)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from raspberry_pi.detection.base import Detector
from raspberry_pi.detection.compressor_monitor import CycleMonitorDetector, StateConsistencyDetector
from raspberry_pi.detection.crash_test import CrashTestDetector
from raspberry_pi.detection.energy_monitor import EnergyMonitorDetector
from raspberry_pi.detection.heartbeat import HeartbeatDetector
from raspberry_pi.detection.sensor_integrity import (
    DuplicateCheckDetector,
    ReferenceCheckDetector,
    SequenceCheckDetector,
    TimestampCheckDetector,
)
from shared.config_loader import REPO_ROOT, ConfigError

DETECTORS: dict[str, type[Detector]] = {c.name: c for c in (
    HeartbeatDetector, CrashTestDetector, ReferenceCheckDetector, TimestampCheckDetector, SequenceCheckDetector,
    DuplicateCheckDetector, CycleMonitorDetector, StateConsistencyDetector, EnergyMonitorDetector)}
DEFAULT_DETECTION_CONFIG = REPO_ROOT / "raspberry_pi" / "config" / "detection.yaml"


@dataclass(frozen=True)
class DetectionConfig:
    detectors: tuple[tuple[str, dict[str, Any]], ...]   # (registry name, params), enabled only
    max_errors_per_detector: int
    stats_interval_s: float
    source_path: Path
    tick_interval_s: float = 5.0

    def build(self, extra: tuple[tuple[str, dict[str, Any]], ...] = ()) -> list[Detector]:
        return [DETECTORS[n](**p) for n, p in self.detectors + extra]


def load_detection_config(path: Path | str | None = None) -> DetectionConfig:
    p = Path(path) if path else DEFAULT_DETECTION_CONFIG
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        raise ConfigError(f"detection config not found: {p}") from None
    eng = raw.get("engine") or {}
    dets = []
    for i, d in enumerate(raw.get("detectors") or []):
        if not isinstance(d, dict) or d.get("type") not in DETECTORS:
            raise ConfigError(f"{p}: detectors[{i}].type must be one of {sorted(DETECTORS)}")
        if d.get("enabled", True):
            params = d.get("params") or {}
            try:
                DETECTORS[d["type"]](**params)  # validate params now, not at the first message
            except (TypeError, ValueError) as exc:
                raise ConfigError(f"{p}: detectors[{i}] ({d['type']}): {exc}") from None
            dets.append((d["type"], params))
    return DetectionConfig(tuple(dets), int(eng.get("max_errors_per_detector", 5)),
                           float(eng.get("stats_interval_s", 60)), p, float(eng.get("tick_interval_s", 5)))
