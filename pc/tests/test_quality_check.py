from __future__ import annotations

from pathlib import Path

import pytest

from pc.analysis.quality_check import check_run, render_markdown, sequence_check
from pc.analysis.run_data import RECEIVED_FILES, load_run
from pc.tests.run_fixtures import make_run, read_received, write_received

import pandas as pd


@pytest.fixture(scope="module")
def clean_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_run(tmp_path_factory.mktemp("q"), duration_s=12 * 3600)


def test_clean_run_passes(clean_run: Path) -> None:
    r = check_run(load_run(clean_run, "development"))
    assert r["pass"], r["issues"]
    assert r["topics"]["primary"]["count"] == 12 * 360
    assert r["topics"]["primary"]["vs_ground_truth"]["reported_ne_round_measured"] == 0
    assert abs(r["topics"]["primary"]["vs_ground_truth"]["noise_reported_minus_true_c"]["std"] - 0.1) < 0.01
    assert abs(r["latency_corrected_all"]["p50_ms"] - 5.0) < 1.01
    assert r["power_inconsistent_with_states"] == 0
    md = render_markdown([r])
    assert "**PASS**" in md and "fx-001" in md


def test_sequence_check_detects_gaps_dups_order() -> None:
    s = sequence_check(pd.DataFrame({"sequence": [1, 2, 4, 4, 3, 6]}))
    assert (s["missing_count"], s["missing_first"], s["duplicate_count"], s["out_of_order"]) == (1, [5], 1, 2)


def _mutate(src: Path, dst_root: Path, key: str, fn) -> Path:  # type: ignore[no-untyped-def]
    d = make_run(dst_root, duration_s=3 * 3600)
    path = d / RECEIVED_FILES[key]
    rows = fn(read_received(path))
    write_received(path, key, rows)
    return d


@pytest.mark.parametrize("key, fn, expect", [
    ("primary", lambda r: r[:10] + r[11:], "missing_count = 1"),
    ("controller", lambda r: r + [r[5]], "duplicate_count = 1"),
    ("energy", lambda r: [dict(x, power_w=77.0) if i == 3 else x for i, x in enumerate(r)], "power_not_a_configured_level"),
    ("primary", lambda r: [dict(x, temperature_c=float(x["temperature_c"]) + 1) if i == 7 else x for i, x in enumerate(r)],
     "reported_ne_round_measured = 1"),
    ("controller", lambda r: [dict(x, defrost_reported=1, compressor_reported=1) if i == 2 else x for i, x in enumerate(r)],
     "compressor_and_defrost_both_on = 1"),
])
def test_defects_are_reported(tmp_path: Path, key: str, fn, expect: str) -> None:  # type: ignore[no-untyped-def]
    d = _mutate(tmp_path, tmp_path, key, fn)
    r = check_run(load_run(d))
    assert not r["pass"]
    assert any(expect in i for i in r["issues"]), r["issues"]
