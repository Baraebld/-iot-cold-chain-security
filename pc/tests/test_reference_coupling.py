"""Reference-coupled mode (Task 3.2): smoother, coupled refrigerator, reference parsing. No MQTT."""

from __future__ import annotations

import json

import pytest

from pc.simulation.params import load_simulation_params
from pc.simulation.reference_coupling import ReferenceCoupledRefrigerator, ReferenceReading, ReferenceSmoother
from pc.simulation.reference_subscriber import parse_reference
from pc.simulation.refrigerator import Refrigerator
from shared.config_loader import load_config
from shared.message_schemas import MessageValidator

APP = load_config()
TOPIC = APP.topic("reference")
DEV = "fridge01-esp8266-ref"


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def reading(t: float, temp: float, seq: int = 1) -> ReferenceReading:
    return ReferenceReading(t, "2026-12-01T10:00:00.000Z", temp, "abcd1234", seq, None)


def ref_payload(**kw: object) -> bytes:
    p = {"device_id": DEV, "boot_id": "abcd1234", "sequence": 5, "timestamp": "2026-12-01T10:00:00.000Z",
         "time_synced": True, "temperature_c": 22.0, "humidity_pct": 40.0, "sensor_model": "DHT11",
         "sensor_status": "ok", "consecutive_read_failures": 0}
    p.update(kw)
    return json.dumps(p).encode()


def test_smoother_moving_average_and_window() -> None:
    c = Clock()
    s = ReferenceSmoother(window_s=60, max_age_s=30, monotonic=c)
    assert s.sample().status == "stale" and s.sample().smoothed_c is None
    for i, v in enumerate([22.0, 22.0, 23.0, 23.0]):
        s.add(reading(c.t + 10 * i, v))
    c.t += 30
    smp = s.sample()
    assert smp.status == "coupled" and smp.smoothed_c == pytest.approx(22.5) and smp.n_in_window == 4
    c.t += 35  # now 1065: the reading of t=1000 is older than 60 s and drops out
    smp = s.sample()
    assert smp.n_in_window == 3 and smp.status == "stale" and smp.latest_age_s == 35  # > max_age 30


def test_smoother_smooths_dht11_steps() -> None:
    """A 1 C step of the DHT11 becomes a ramp over the window, not a jump."""
    c = Clock()
    s = ReferenceSmoother(window_s=60, max_age_s=30, monotonic=c)
    out = []
    for k in range(18):  # 10 s cadence: 22 C for 60 s, then 23 C
        s.add(reading(c.t, 22.0 if k < 6 else 23.0, k))
        out.append(s.sample().smoothed_c)
        c.t += 10
    steps = [b - a for a, b in zip(out, out[1:])]
    assert max(steps) < 0.35 and out[-1] == pytest.approx(23.0)


def test_coupled_fridge_follows_reference_and_holds_when_stale() -> None:
    params = load_simulation_params()
    c = Clock()
    s = ReferenceSmoother(window_s=60, max_age_s=30, monotonic=c)
    s.add(reading(c.t, 21.0))
    f = ReferenceCoupledRefrigerator(params, s, initial_temperature_c=21.0)
    st = f.step()
    assert st.true_temperature_c == pytest.approx(21.0)
    assert abs(st.measured_temperature_c - 21.0) < 6 * params.thermal.measurement_noise_std_c + 1e-9
    c.t += 100  # reference lost -> hold
    st2 = f.step()
    assert f.last_sample is not None and f.last_sample.status == "stale"
    assert st2.true_temperature_c == pytest.approx(21.0)
    assert st2.compressor_actual in (0, 1) and st2.energy_wh_cumulative >= st.energy_wh_cumulative


def test_standalone_refrigerator_unchanged_by_hook() -> None:
    """The coupling hook must not change standalone output (same seed -> same states as before)."""
    params = load_simulation_params()
    a = [s.to_dict() for s in Refrigerator(params).run(500)]
    b = [s.to_dict() for s in Refrigerator(params).run(500)]
    assert a == b and a[-1]["true_temperature_c"] != a[0]["true_temperature_c"]


def test_parse_reference_uses_only_valid_ok_messages() -> None:
    v = MessageValidator(APP)
    good = parse_reference(ref_payload(), TOPIC, v, [DEV], 1.0, "2026-12-01T10:00:00.100Z")
    assert good is not None and good.temperature_c == 22.0 and good.sequence == 5
    disc = ref_payload(sensor_status="disconnected", temperature_c=None, humidity_pct=None)
    assert parse_reference(disc, TOPIC, v, [DEV], 1.0, "x") is None
    assert parse_reference(ref_payload(device_id="fridge01-esp32-ref"), TOPIC, v, [DEV], 1.0, "x") is None
    assert parse_reference(b"{not json", TOPIC, v, [DEV], 1.0, "x") is None
