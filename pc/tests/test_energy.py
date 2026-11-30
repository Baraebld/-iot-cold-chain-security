from __future__ import annotations

import pytest

from pc.simulation.energy import EnergyMeter, power_w
from pc.tests.sim_helpers import default_params

EN = default_params().energy


def test_power_levels() -> None:
    assert power_w(EN, False, False) == EN.standby_power_w
    assert power_w(EN, True, False) == EN.standby_power_w + EN.compressor_power_w
    assert power_w(EN, False, True) == EN.standby_power_w + EN.defrost_heater_power_w


def test_meter_integrates_power_times_time() -> None:
    m = EnergyMeter()
    assert m.add(100.0, 3600) == pytest.approx(100.0)        # 100 W for 1 h = 100 Wh
    assert m.add(5.0, 1800) == pytest.approx(2.5)
    assert m.cumulative_wh == pytest.approx(102.5)


def test_meter_rejects_negative() -> None:
    with pytest.raises(ValueError):
        EnergyMeter().add(-1.0, 10)
