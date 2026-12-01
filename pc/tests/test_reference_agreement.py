"""Agreement characterisation (Task 3.2) on a synthetic coupled stream."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from pc.analysis.reference_agreement import characterize, round_up

T0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def synthetic(n: int = 720, offset: float = 0.0, gap: tuple[int, int] | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(1)
    true = 22.0 + 0.8 * np.sin(np.arange(n) / 120)          # slow room-air drift
    dht = np.round(true)                                     # DHT11: 1 C steps
    refs, prims = [], []
    for k in range(n):
        t = T0 + timedelta(seconds=10 * k)
        down = gap is not None and gap[0] <= k < gap[1]
        refs.append({"receive_time": iso(t), "boot_id": "b1", "sequence": k + 1, "timestamp": iso(t),
                     "time_synced": 1, "temperature_c": None if down else dht[k], "humidity_pct": None if down else 40.0,
                     "sensor_status": "disconnected" if down else "ok", "consecutive_read_failures": 3 if down else 0})
        sm = dht[max(0, k - 5):k + 1].mean()
        prims.append({"receive_time": iso(t + timedelta(seconds=3)), "temperature_c": sm + rng.normal(0, 0.1) + offset})
    return pd.DataFrame(prims), pd.DataFrame(refs)


def test_round_up() -> None:
    assert round_up(2.5) == 2.5 and round_up(2.51) == 3.0 and round_up(2.0001) == 2.5


def test_normal_agreement_gives_tolerance_in_expected_range() -> None:
    p, r = synthetic()
    stats, pairs = characterize(p, r)
    assert stats["pairing"]["skipped_no_fresh_reference"] == 0
    assert stats["abs_difference_smoothed_c"]["p99"] < 1.0
    assert 2.5 <= stats["tolerance"]["tolerance_c"] <= 3.0
    assert stats["reference_age_at_primary_s"]["p50"] == 3.0
    assert stats["reference_stream"]["sequence_gaps"] == 0
    d = stats["spoof_offset_detectability"]
    assert d["never_detected_below_c"] > 1.5 and d["min_reliably_detected_offset_c"] < 5.0


def test_disconnected_reference_is_not_paired() -> None:
    p, r = synthetic(gap=(300, 360))
    stats, _ = characterize(p, r)
    # 60 messages without an ok reference; the first ~3 still pair with the last ok one (<= 30 s old)
    assert 55 <= stats["pairing"]["skipped_no_fresh_reference"] <= 60
    assert stats["reference_stream"]["status_counts"]["disconnected"] == 60
