"""Task 2.3: capture tool, replay attack (verbatim / retimed / refreshed), replay analysis (offline)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from pc.attacks import capture as capture_mod
from pc.attacks.attack_runner import SOURCE_INJECT, SOURCE_SIMULATOR, SOURCE_SUBSTITUTE, run_experiment
from pc.attacks.capture import LiveRecorder, from_run, load_capture, write_capture
from pc.attacks.compare_runs import compare
from pc.attacks.experiment import EXPERIMENTS_DIR, ExperimentConfig, load_experiment
from pc.attacks.replay import Replay
from pc.attacks.verify_replay import offline_analysis
from pc.simulation.run_simulator import prepare_run_dir
from shared.config_loader import DEFAULT_CONFIG_PATH, ConfigError, load_config
from shared.message_schemas import MessageValidator

APP = load_config(DEFAULT_CONFIG_PATH)
SIM_CFG = "experiments/configurations/baseline/baseline-001.yaml"
PRIMARY = APP.topics["primary"]


class Recorder:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.acked, self.unacked = 0, 0

    def publish(self, topic: str, payload: str) -> int:
        self.sent.append((topic, payload))
        return 0

    def close(self) -> None:
        pass


def write_cfg(tmp: Path, eid: str, mode: str, params: str, start: float = 1200, dur: float = 600,
              run: str = "1h", typ: str = "replay") -> Path:
    p = tmp / f"{eid}.yaml"
    p.write_text(f"""experiment_id: {eid}
simulation: {{config: {SIM_CFG}, seed: 1001, duration: {run}, speedup: 0}}
attack:
  type: {typ}
  mode: {mode}
  start_offset_s: {start}
  duration_s: {dur}
  target_topics: [primary]
  params: {params}
  expected_effect: test
""", encoding="utf-8")
    return p


def go(tmp: Path, cfg: ExperimentConfig, run_id: str | None = None,
       attack: Any = None) -> tuple[Path, Recorder, Recorder]:
    sim, att = Recorder(), Recorder()
    d = prepare_run_dir(tmp / "out", run_id or cfg.experiment_id, overwrite=True)
    run_experiment(cfg, APP, d, sim, att, attack, run_id=run_id)
    meta = {"run_id": run_id or cfg.experiment_id, "attack": {"params": dict(cfg.attack.params)}}
    (d / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")
    return d, sim, att


def records(d: Path) -> list[dict[str, Any]]:
    return [json.loads(l) for l in (d / "sent_messages.jsonl").read_text(encoding="utf-8").splitlines()]


@pytest.fixture()
def caps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A source run (null attack, run_id src-001) and a 10-minute capture of it (sim 600..1190)."""
    capdir = tmp_path / "captures"
    monkeypatch.setattr(capture_mod, "CAPTURE_DIR", capdir)
    src = load_experiment(write_cfg(tmp_path, "src-001", "inject", "{}", typ="null_attack"))
    d, _, _ = go(tmp_path / "src", src)
    recs, source = from_run(d, 600, 1200)
    write_capture("cap-test", recs, source, capdir)
    return capdir


def cfg(tmp: Path, variant: str, mode: str | None = None, dur: float = 600, extra: str = "",
        eid: str = "r-001") -> ExperimentConfig:
    mode = mode or ("substitute" if variant == "refreshed" else "inject")
    return load_experiment(write_cfg(tmp, eid, mode, f"{{capture_id: cap-test, variant: {variant}{extra}}}", dur=dur))


# --- capture ------------------------------------------------------------------------------------------

def test_capture_from_run_keeps_exact_bytes_and_segment(tmp_path: Path, caps: Path) -> None:
    cap = load_capture("cap-test", caps)
    assert cap.meta["count"] == 60 and cap.meta["gaps"] == 0 and cap.meta["interval_sim_s"] == 10
    assert cap.meta["source"]["run_id"] == "src-001" and cap.meta["data_origin"] == "simulated"
    src = [r for r in records(tmp_path / "src" / "out" / "src-001")
           if r["topic_name"] == "primary" and 600 <= r["sim_time_s"] < 1200]
    assert [c["payload_text"] for c in cap.records] == [json.dumps(r["payload"], separators=(",", ":")) for r in src]
    assert [c["original_sequence"] for c in cap.records] == list(range(60, 120))


def test_capture_tamper_and_overwrite_are_detected(caps: Path) -> None:
    data = caps / "cap-test.jsonl"
    data.write_text(data.read_text(encoding="utf-8").replace('"original_sequence":60', '"original_sequence":61', 1),
                    encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match="modified"):
        load_capture("cap-test", caps)
    with pytest.raises(FileExistsError):
        write_capture("cap-test", [{"topic": PRIMARY, "topic_name": "primary", "payload_text": "{}"}], {}, caps)
    with pytest.raises(ValueError, match="invalid capture_id"):
        load_capture("../etc/passwd", caps)


def test_live_recorder_keeps_raw_payload_and_skips_garbage() -> None:
    rec = LiveRecorder(PRIMARY, "primary", max_messages=2)
    good = b'{"device_id":"d","run_id":"x","sequence":7,"timestamp":"2026-01-01T00:00:00.000Z","sim_time_s":70.0,"temperature_c":4.2}'
    for topic, payload in [(PRIMARY, good), (PRIMARY, b"\xff"), (PRIMARY, b"[1]"), ("lab/other", good), (PRIMARY, good),
                           (PRIMARY, good)]:
        rec.on_message(None, None, SimpleNamespace(topic=topic, payload=payload))
    assert len(rec.records) == 2 and rec.skipped == 2 and rec.done.is_set()
    r = rec.records[0]
    assert r["payload_text"] == good.decode() and r["original_sequence"] == 7 and r["receive_clock"] == "pc"


# --- validation ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("variant, mode, extra, match", [
    ("verbatim", "substitute", "", "runs in mode"),
    ("retimed", "substitute", "", "runs in mode"),
    ("refreshed", "inject", "", "runs in mode"),
    ("verbatim", "inject", ", loop: true", "loop does not apply"),
    ("retimed", "inject", ", loop: 1", "loop must be"),
    ("banana", "inject", "", "variant"),
    ("retimed", "inject", ", colour: red", "unknown params"),
])
def test_invalid_replay_configs(tmp_path: Path, caps: Path, variant: str, mode: str, extra: str, match: str) -> None:
    with pytest.raises((ConfigError, ValueError), match=match):
        cfg(tmp_path, variant, mode, extra=extra)


def test_window_longer_than_capture_needs_loop(tmp_path: Path, caps: Path) -> None:
    with pytest.raises((ConfigError, ValueError), match="covers 600"):
        cfg(tmp_path, "retimed", dur=900)
    assert cfg(tmp_path, "retimed", dur=900, extra=", loop: true").attack.params["loop"] is True


def test_missing_capture_is_a_config_error(tmp_path: Path, caps: Path) -> None:
    p = write_cfg(tmp_path, "r-002", "inject", "{capture_id: nope, variant: retimed}")
    with pytest.raises((ConfigError, FileNotFoundError), match="not found"):
        load_experiment(p)


# --- variants ------------------------------------------------------------------------------------------

def test_verbatim_is_byte_identical_burst(tmp_path: Path, caps: Path) -> None:
    d, sim, att = go(tmp_path, cfg(tmp_path, "verbatim"))
    cap = load_capture("cap-test", caps)
    assert att.sent == [(PRIMARY, c["payload_text"]) for c in cap.records]  # exact bytes, capture order
    inj = [r for r in records(d) if r["source"] == SOURCE_INJECT]
    assert {r["step"] for r in inj} == {120}  # all in the first attack step (t = 1200 = start)
    assert {r["payload"]["run_id"] for r in inj} == {"src-001"}
    v = MessageValidator(APP)
    assert all(v.validate(t, p.encode()).valid for t, p in att.sent)


def test_retimed_paces_like_the_original_and_reproduces_gaps(tmp_path: Path, caps: Path) -> None:
    # remove 3 messages from the capture -> a 40 s gap that the replay must reproduce
    cap = load_capture("cap-test", caps)
    recs = [dict(r) for r in cap.records if r["original_sequence"] not in (70, 71, 72)]
    write_capture("cap-test", recs, cap.meta["source"], caps, overwrite=True)
    d, _, att = go(tmp_path, cfg(tmp_path, "retimed"))
    inj = [r for r in records(d) if r["source"] == SOURCE_INJECT]
    assert len(inj) == 57 == len(att.sent)
    steps = [r["step"] for r in inj]
    first = steps[0]
    expected = [first + (r["original_sim_time_s"] - 600) / 10 for r in recs]
    assert steps == expected
    assert [p for _, p in att.sent] == [r["payload_text"] for r in recs]  # byte-identical, stale timestamps


def test_retimed_loop_restarts_capture(tmp_path: Path, caps: Path) -> None:
    d, _, _ = go(tmp_path, cfg(tmp_path, "retimed", dur=900, extra=", loop: true"))
    seqs = [r["payload"]["sequence"] for r in records(d) if r["source"] == SOURCE_INJECT]
    assert seqs == list(range(60, 120)) + list(range(60, 90))


def test_refreshed_keeps_device_envelope_and_replays_values(tmp_path: Path, caps: Path) -> None:
    c = cfg(tmp_path, "refreshed")
    d, sim, att = go(tmp_path, c)
    assert att.sent == []
    prim = [r for r in records(d) if r["topic_name"] == "primary"]
    sub = [r for r in prim if r["source"] == SOURCE_SUBSTITUTE]
    vals = [json.loads(x["payload_text"])["temperature_c"] for x in load_capture("cap-test", caps).records]
    assert [r["payload"]["temperature_c"] for r in sub] == vals
    assert [r["payload"]["sequence"] for r in prim] == list(range(1, 361))  # continued, no duplicates
    assert {r["payload"]["run_id"] for r in prim} == {"r-001"}
    assert all(r["payload"]["sim_time_s"] == r["sim_time_s"] for r in sub)  # fresh


def test_ground_truth_unaffected_and_metadata_describes_capture(tmp_path: Path, caps: Path) -> None:
    c = cfg(tmp_path, "retimed")
    d1, _, _ = go(tmp_path / "a", c)
    d2, _, _ = go(tmp_path / "b", cfg(tmp_path, "refreshed", eid="r-002"))
    g1 = (d1 / "ground_truth.csv").read_text(encoding="utf-8").splitlines()
    g2 = (d2 / "ground_truth.csv").read_text(encoding="utf-8").splitlines()
    strip = lambda ls: [l.split(",", 1)[1] for l in ls]  # drop wall_time column
    assert strip(g1) == strip(g2)
    desc = Replay(c.attack, caps).describe()["replay"]
    assert desc["capture_id"] == "cap-test" and desc["variant"] == "retimed"
    assert desc["replay_interval_planned_sim_s"] == [1200, 1800]
    assert desc["capture_sha256"] == load_capture("cap-test", caps).meta["sha256"]


# --- analysis + reproducibility -------------------------------------------------------------------------

@pytest.mark.parametrize("variant, per_step, same_run_id", [("verbatim", 60, False), ("retimed", 1, False),
                                                             ("refreshed", 1, True)])
def test_offline_analysis(tmp_path: Path, caps: Path, variant: str, per_step: int, same_run_id: bool) -> None:
    d, _, _ = go(tmp_path, cfg(tmp_path, variant))
    a = offline_analysis(d, caps)
    assert a["replayed_messages"] == 60
    assert a["content_matches_capture"]["matched"] == 60
    assert a["messages_per_step"]["max"] == per_step
    assert (list(a["run_ids_in_replayed_payloads"]) == ["r-001"]) is same_run_id
    assert a["replayed_sequences_equal_capture_original"] == (0 if same_run_id else 60)


@pytest.mark.parametrize("variant", ["verbatim", "retimed", "refreshed"])
def test_replay_runs_are_reproducible(tmp_path: Path, caps: Path, variant: str) -> None:
    c = cfg(tmp_path, variant)
    a, _, _ = go(tmp_path, c)
    b, _, _ = go(tmp_path, c, run_id="r-001.r2")
    ok, lines = compare(a, b)
    assert ok, lines


def test_registered_replay_experiments_are_valid() -> None:
    for eid, variant in [("replay-verbatim", "verbatim"), ("replay-retimed", "retimed"),
                         ("replay-refreshed", "refreshed")]:
        c = load_experiment(EXPERIMENTS_DIR / f"{eid}.yaml")
        assert c.attack.type == "replay" and c.attack.params["variant"] == variant
        assert c.attack.params["capture_id"] == "cap-baseline001-primary-0030-0400" and c.faults
