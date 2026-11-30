from __future__ import annotations

import csv
import json
from dataclasses import replace
from pathlib import Path

import pytest

from pc.simulation.reporting import IdentityReporter
from pc.simulation.refrigerator import Refrigerator
from pc.simulation.run_simulator import NullTransport, parse_duration, prepare_run_dir, run
from pc.tests.sim_helpers import default_params
from shared.config_loader import DEFAULT_CONFIG_PATH, ConfigError, load_config
from shared.message_schemas import MessageValidator

APP = load_config(DEFAULT_CONFIG_PATH)


class RecordingTransport:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def publish(self, topic: str, payload: str) -> int:
        self.sent.append((topic, payload))
        return 0

    def close(self) -> None:
        pass


def do_run(tmp_path: Path, duration_s: float = 3600, run_id: str = "t-001") -> tuple[RecordingTransport, Path]:
    tr = RecordingTransport()
    d = prepare_run_dir(tmp_path, run_id, overwrite=False)
    res = run(default_params(), APP, run_id, duration_s, speedup=0, run_dir=d, transport=tr)
    assert res.completed and res.steps == int(duration_s / 10)
    return tr, d


@pytest.mark.parametrize("text, seconds", [("1800", 1800), ("90s", 90), ("30m", 1800), ("24h", 86400), ("7d", 604800), ("1.5h", 5400)])
def test_parse_duration(text: str, seconds: float) -> None:
    assert parse_duration(text) == seconds


def test_every_published_message_is_schema_valid(tmp_path: Path) -> None:
    tr, _ = do_run(tmp_path)
    v = MessageValidator(APP)
    assert len(tr.sent) == 3 * 360
    for topic, payload in tr.sent:
        r = v.validate(topic, payload.encode())
        assert r.valid, (topic, r.reason)


def test_sequences_per_topic_start_at_1_and_are_gapless(tmp_path: Path) -> None:
    tr, _ = do_run(tmp_path)
    by_topic: dict[str, list[int]] = {}
    for topic, payload in tr.sent:
        by_topic.setdefault(topic, []).append(json.loads(payload)["sequence"])
    assert set(by_topic) == {APP.topic("primary"), APP.topic("controller"), APP.topic("energy")}
    for seqs in by_topic.values():
        assert seqs == list(range(1, 361))


def test_ground_truth_csv_matches_model_and_is_separate_from_reported(tmp_path: Path) -> None:
    tr, d = do_run(tmp_path)
    rows = list(csv.DictReader((d / "ground_truth.csv").open(encoding="utf-8")))
    expected = Refrigerator(default_params()).run(360)
    assert len(rows) == 360
    for row, st in zip(rows, expected):
        assert float(row["true_temperature_c"]) == st.true_temperature_c
        assert int(row["compressor_actual"]) == st.compressor_actual
        assert row["wall_time"].endswith("Z")
    # reported primary temperature = measured (rounded), never the true value field
    prim = [json.loads(p) for t, p in tr.sent if t == APP.topic("primary")]
    assert [p["temperature_c"] for p in prim] == [round(s.measured_temperature_c, 3) for s in expected]
    assert all("true_temperature_c" not in p for p in prim)
    assert [p["sim_time_s"] for p in prim] == [s.sim_time_s for s in expected]


def test_identity_reporter_mapping() -> None:
    s = Refrigerator(default_params()).step()
    rep = IdentityReporter().report(s)
    assert rep["controller"] == {"compressor_reported": s.compressor_actual, "defrost_reported": s.defrost_actual}
    assert rep["energy"]["power_w"] == s.power_w
    assert rep["primary"]["temperature_c"] == round(s.measured_temperature_c, 3)


def test_local_message_log_equals_sent(tmp_path: Path) -> None:
    tr, d = do_run(tmp_path, duration_s=600)
    logged = [json.loads(l) for l in (d / "published_messages.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(r["topic"], json.dumps(r["payload"], separators=(",", ":"))) for r in logged] == tr.sent


def test_same_seed_same_ground_truth(tmp_path: Path) -> None:
    _, d1 = do_run(tmp_path, run_id="a")
    _, d2 = do_run(tmp_path, run_id="b")
    strip = lambda p: [r[1:] for r in csv.reader(p.open(encoding="utf-8"))]  # drop wall_time column  # noqa: E731
    assert strip(d1 / "ground_truth.csv") == strip(d2 / "ground_truth.csv")


def test_run_dir_protection(tmp_path: Path) -> None:
    do_run(tmp_path, duration_s=60, run_id="x")
    with pytest.raises(ConfigError, match="already exists"):
        prepare_run_dir(tmp_path, "x", overwrite=False)
    assert prepare_run_dir(tmp_path, "x", overwrite=True).exists()
    with pytest.raises(ConfigError, match="invalid run_id"):
        prepare_run_dir(tmp_path, "../evil", overwrite=False)


def test_stop_flag_ends_run_early(tmp_path: Path) -> None:
    d = prepare_run_dir(tmp_path, "s", overwrite=False)
    calls = {"n": 0}

    def stop() -> bool:
        calls["n"] += 1
        return calls["n"] > 20

    res = run(default_params(), APP, "s", 3600, 0, d, NullTransport(), stop_flag=stop)
    assert not res.completed and 0 < res.steps < 360


def test_cli_dry_run_writes_metadata_and_config(tmp_path: Path) -> None:
    from pc.simulation.run_simulator import main

    rc = main(["--run-id", "cli-1", "--duration", "10m", "--speedup", "0", "--no-mqtt", "--seed", "7",
               "--out-root", str(tmp_path)])
    assert rc == 0
    d = tmp_path / "cli-1"
    meta = json.loads((d / "run_metadata.json").read_text(encoding="utf-8"))
    assert meta["run_id"] == "cli-1" and meta["seed"] == 7 and meta["data_origin"] == "simulated"
    assert meta["completed"] is True and meta["steps"] == 60 and meta["published"] == {"primary": 60, "controller": 60, "energy": 60}
    assert "commit" in meta["git"]
    assert (d / "config" / "simulation.yaml").exists() and (d / "config" / "default.yaml").exists()
    assert json.loads((d / "config" / "params_resolved.json").read_text(encoding="utf-8"))["seed"] == 7
    assert not any("secret" in p.name for p in d.rglob("*"))
