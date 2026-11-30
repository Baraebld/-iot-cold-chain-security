"""Helpers shared by the simulation tests."""

from __future__ import annotations

from dataclasses import replace
from typing import Sequence

from pc.simulation.params import SimulationParams, load_simulation_params
from pc.simulation.refrigerator import TrueState


def default_params(**overrides: dict[str, object]) -> SimulationParams:
    """Default params with per-section overrides, e.g. thermal={'measurement_noise_std_c': 0.0}."""
    p = load_simulation_params()
    for section, values in overrides.items():
        p = replace(p, **{section: replace(getattr(p, section), **values)})
    return p


def runs(states: Sequence[TrueState], field: str, dt_s: float) -> list[tuple[int, float, float]]:
    """Run-length encode a 0/1 state field into (value, start_s, end_s) intervals.

    Each TrueState describes the interval [sim_time_s - dt_s, sim_time_s)."""
    out: list[tuple[int, float, float]] = []
    for s in states:
        v = getattr(s, field)
        if out and out[-1][0] == v:
            out[-1] = (v, out[-1][1], s.sim_time_s)
        else:
            out.append((v, s.sim_time_s - dt_s, s.sim_time_s))
    return out
