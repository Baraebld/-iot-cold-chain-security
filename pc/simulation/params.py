"""Load and validate the SIMULATED refrigerator parameters (shared/config/simulation.yaml)."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

from shared.config_loader import REPO_ROOT, ConfigError

DEFAULT_SIMULATION_CONFIG = REPO_ROOT / "shared" / "config" / "simulation.yaml"
SIM_CONFIG_ENV_VAR = "COLDCHAIN_SIM_CONFIG"


@dataclass(frozen=True)
class ThermalParams:
    initial_temperature_c: float
    ambient_temperature_c: float
    tau_leak_s: float
    cooling_rate_c_per_s: float
    defrost_heat_rate_c_per_s: float
    measurement_noise_std_c: float


@dataclass(frozen=True)
class ThermostatParams:
    setpoint_c: float
    hysteresis_band_c: float
    min_on_s: float
    min_off_s: float
    initial_compressor_on: bool

    @property
    def on_threshold_c(self) -> float:
        return self.setpoint_c + self.hysteresis_band_c

    @property
    def off_threshold_c(self) -> float:
        return self.setpoint_c - self.hysteresis_band_c


@dataclass(frozen=True)
class DefrostParams:
    enabled: bool
    interval_s: float
    duration_s: float
    first_offset_s: float


@dataclass(frozen=True)
class EnergyParams:
    compressor_power_w: float
    standby_power_w: float
    defrost_heater_power_w: float


@dataclass(frozen=True)
class SimulationParams:
    dt_s: float
    seed: int
    speedup: float
    thermal: ThermalParams
    thermostat: ThermostatParams
    defrost: DefrostParams
    energy: EnergyParams

    def to_dict(self) -> dict[str, Any]:
        """Plain dict, e.g. for saving the exact parameters next to a run's data."""
        return asdict(self)


def _num(section: Mapping[str, Any], key: str, where: str, *, minimum: float | None = None,
         exclusive: bool = False) -> float:
    if key not in section:
        raise ConfigError(f"missing simulation parameter '{where}.{key}'")
    v = section[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ConfigError(f"simulation parameter '{where}.{key}' must be a number")
    v = float(v)
    if minimum is not None and (v <= minimum if exclusive else v < minimum):
        raise ConfigError(f"simulation parameter '{where}.{key}'={v} must be {'>' if exclusive else '>='} {minimum}")
    return v


def _bool(section: Mapping[str, Any], key: str, where: str) -> bool:
    v = section.get(key)
    if not isinstance(v, bool):
        raise ConfigError(f"simulation parameter '{where}.{key}' must be true/false")
    return v


def _section(data: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    s = data.get(name)
    if not isinstance(s, dict):
        raise ConfigError(f"missing section '{name}' in simulation config")
    return s


def params_from_dict(data: Mapping[str, Any]) -> SimulationParams:
    sim, th, ts, df, en = (_section(data, n) for n in ("simulation", "thermal", "thermostat", "defrost", "energy"))
    seed = sim.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ConfigError("simulation.seed must be a non-negative integer")
    p = SimulationParams(
        dt_s=_num(sim, "dt_s", "simulation", minimum=0, exclusive=True),
        seed=seed,
        speedup=_num(sim, "speedup", "simulation", minimum=0, exclusive=True),
        thermal=ThermalParams(
            initial_temperature_c=_num(th, "initial_temperature_c", "thermal"),
            ambient_temperature_c=_num(th, "ambient_temperature_c", "thermal"),
            tau_leak_s=_num(th, "tau_leak_s", "thermal", minimum=0, exclusive=True),
            cooling_rate_c_per_s=_num(th, "cooling_rate_c_per_s", "thermal", minimum=0),
            defrost_heat_rate_c_per_s=_num(th, "defrost_heat_rate_c_per_s", "thermal", minimum=0),
            measurement_noise_std_c=_num(th, "measurement_noise_std_c", "thermal", minimum=0),
        ),
        thermostat=ThermostatParams(
            setpoint_c=_num(ts, "setpoint_c", "thermostat"),
            hysteresis_band_c=_num(ts, "hysteresis_band_c", "thermostat", minimum=0, exclusive=True),
            min_on_s=_num(ts, "min_on_s", "thermostat", minimum=0),
            min_off_s=_num(ts, "min_off_s", "thermostat", minimum=0),
            initial_compressor_on=_bool(ts, "initial_compressor_on", "thermostat"),
        ),
        defrost=DefrostParams(
            enabled=_bool(df, "enabled", "defrost"),
            interval_s=_num(df, "interval_s", "defrost", minimum=0, exclusive=True),
            duration_s=_num(df, "duration_s", "defrost", minimum=0, exclusive=True),
            first_offset_s=_num(df, "first_offset_s", "defrost", minimum=0),
        ),
        energy=EnergyParams(
            compressor_power_w=_num(en, "compressor_power_w", "energy", minimum=0),
            standby_power_w=_num(en, "standby_power_w", "energy", minimum=0),
            defrost_heater_power_w=_num(en, "defrost_heater_power_w", "energy", minimum=0),
        ),
    )
    if p.defrost.duration_s >= p.defrost.interval_s:
        raise ConfigError("defrost.duration_s must be shorter than defrost.interval_s")
    return p


def load_simulation_params(path: str | os.PathLike[str] | None = None) -> SimulationParams:
    cfg_path = Path(path or os.environ.get(SIM_CONFIG_ENV_VAR) or DEFAULT_SIMULATION_CONFIG)
    try:
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"simulation config not found: {cfg_path}") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {cfg_path}: {exc}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"simulation config root must be a mapping: {cfg_path}")
    return params_from_dict(data)
