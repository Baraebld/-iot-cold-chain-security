"""Task 2.5: dataset section of experiment configs, index / split, dataset checks and per-experiment plot."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

import pc.analysis.verify_attacks as va
from pc.analysis.plot_experiment import plot
from pc.attacks.attack_runner import main as runner_main
from pc.attacks.experiment import load_experiment
from shared.config_loader import ConfigError
SIM_CFG = "experiments/configurations/baseline/baseline-001.yaml"
START, DUR = 3600, 1800  # window 1:00-1:30 in a 2 h run


def cfg_text(eid: str, typ: str, mode: str, targets: str, params: str, dataset: str) -> str:
    return f"""experiment_id: {eid}
simulation: {{config: {SIM_CFG}, seed: 1001, duration: 2h, speedup: 0}}
attack:
  type: {typ}
  mode: {mode}
  start_offset_s: {START}
  duration_s: {DUR}
  target_topics: {targets}
  params: {params}
  expected_effect: test
{dataset}"""


CONTROL_DS = "dataset: {split: development, role: control, baseline: baseline-001}\n"
ATTACK_DS = "dataset: {split: development, control: t-control}\n"
SPEC = {
    "t-control": ("null_attack", "inject", "[primary, controller, energy]", "{}", CONTROL_DS),
    "t-spoof": ("temperature_spoofing", "substitute", "[primary]", "{variant: offset, offset_c: -2.0}", ATTACK_DS),
    "t-inject": ("temperature_spoofing", "inject", "[primary]", "{variant: constant, value_c: 30.0}", ATTACK_DS),
    "t-ctrl": ("controller_manipulation", "substitute", "[controller]", "{report: normal_cooling, energy: honest}",
               ATTACK_DS),
}


def run(tmp: Path, eid: str) -> tuple[Path, object]:
    p = tmp / "cfg" / f"{eid}.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(cfg_text(eid, *SPEC[eid]), encoding="utf-8")
    c = load_experiment(p)
    assert runner_main([str(p), "--no-mqtt", "--out-root", str(tmp / "out"), "--log-level", "WARNING"]) == 0
    return tmp / "out" / eid, c


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[Path, object]]:
    tmp = tmp_path_factory.mktemp("ds")
    return {eid: run(tmp, eid) for eid in SPEC}


# --- dataset section ------------------------------------------------------------------------------

@pytest.mark.parametrize("dataset, match", [
    ("dataset: {split: training, control: c}\n", "split"),
    ("dataset: {split: development}\n", "control"),
    ("dataset: {split: development, role: control, control: c}\n", "no dataset.control"),
    ("dataset: {split: development, role: victim, control: c}\n", "role"),
    ("dataset: {split: development, control: c, seed: 3}\n", "unknown"),
    ("dataset: {split: development, control: x-001}\n", "own control"),
    ("dataset: [development]\n", "mapping"),
])
def test_invalid_dataset_section(tmp_path: Path, dataset: str, match: str) -> None:
    p = tmp_path / "x-001.yaml"
    p.write_text(cfg_text("x-001", *SPEC["t-spoof"][:4], dataset), encoding="utf-8")
    with pytest.raises(ConfigError, match=match):
        load_experiment(p)


def test_dataset_section_optional(tmp_path: Path) -> None:
    p = tmp_path / "x-001.yaml"
    p.write_text(cfg_text("x-001", *SPEC["t-spoof"][:4], ""), encoding="utf-8")
    assert load_experiment(p).dataset is None


# --- index and split of the real dataset ---------------------------------------------------------

def test_index_covers_every_experiment_and_split_is_clean() -> None:
    idx = va.build_index()
    ids = {r["experiment_id"] for r in idx}
    assert len(idx) == len(list(va.EXPERIMENTS_DIR.glob("*.yaml")))  # every config is in the dataset
    for r in idx:
        if r["role"] == "attack":
            assert r["control"] in ids
        assert r["ground_truth_modified"] == (r["attack_type"] == "controller_manipulation")
    assert {r["split"] for r in idx} == {"development", "evaluation"}
    assert va.check_split(idx).ok
    types = {(r["split"], r["attack_type"]) for r in idx}
    for split in ("development", "evaluation"):  # every attack and a control in both splits
        for typ in ("null_attack", "temperature_spoofing", "replay", "controller_manipulation"):
            assert (split, typ) in types


def test_write_index(tmp_path: Path) -> None:
    p = va.write_index(va.build_index(), tmp_path / "index.csv")
    with p.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows and list(rows[0]) == va.INDEX_FIELDS
    assert b"\r\n" not in p.read_bytes()


# --- checks on offline runs ----------------------------------------------------------------------

def test_labels_and_honest_pass(runs) -> None:
    for eid, (d, c) in runs.items():
        ck = va.Checks()
        win = va.check_labels(d, c, ck)
        va.check_honest(d, c, win, ck)
        assert ck.ok, (eid, ck.items)
        assert win["attacked_steps"] == DUR // 10


def test_control_has_no_attacker_messages(runs) -> None:
    d, c = runs["t-control"]
    ck = va.Checks()
    assert va.check_labels(d, c, ck)["attacker_messages"] == {}
    d, c = runs["t-inject"]
    assert va.check_labels(d, c, va.Checks())["attacker_messages"] == {"attacker_inject": DUR // 10}


def _copy(d: Path, tmp: Path) -> Path:
    import shutil
    out = tmp / d.name
    shutil.copytree(d, out)
    return out


def test_report_tampered_outside_window_is_caught(runs, tmp_path: Path) -> None:
    d, c = runs["t-spoof"]
    d = _copy(d, tmp_path)
    lines = (d / "ground_truth.csv").read_text(encoding="utf-8").splitlines()
    h = lines[0].split(",")
    row = lines[5].split(",")  # step 5, before the window
    i = h.index("reported_temperature_c")
    row[i] = f"{float(row[i]) - 2:.3f}"
    lines[5] = ",".join(row)
    (d / "ground_truth.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    ck = va.Checks()
    va.check_honest(d, c, va.check_labels(d, c, ck), ck)
    assert not ck.ok


def test_non_target_topic_changed_inside_window_is_caught(runs, tmp_path: Path) -> None:
    d, c = runs["t-spoof"]  # target primary only: a controller report differing inside the window is a failure
    d = _copy(d, tmp_path)
    lines = (d / "ground_truth.csv").read_text(encoding="utf-8").splitlines()
    h = lines[0].split(",")
    step = START // 10 + 5
    row = lines[step].split(",")
    i = h.index("reported_defrost")
    row[i] = "1" if row[i] == "0" else "0"
    lines[step] = ",".join(row)
    (d / "ground_truth.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    ck = va.Checks()
    va.check_honest(d, c, va.check_labels(d, c, ck), ck)
    assert not ck.ok


def test_attacker_message_outside_window_is_caught(runs, tmp_path: Path) -> None:
    d, c = runs["t-inject"]
    d = _copy(d, tmp_path)
    recs = [json.loads(x) for x in (d / "sent_messages.jsonl").read_text(encoding="utf-8").splitlines()]
    fake = next(r for r in recs if r["source"] == "attacker_inject")
    recs.append({**fake, "step": 3, "sim_time_s": 30.0, "attack_active": False})
    (d / "sent_messages.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    ck = va.Checks()
    va.check_labels(d, c, ck)
    assert not ck.ok


def _patch_dirs(monkeypatch: pytest.MonkeyPatch, runs) -> dict:
    out_root = next(iter(runs.values()))[0].parent
    monkeypatch.setattr(va, "DATASET_DIR", out_root)
    monkeypatch.setattr(va, "EXPERIMENTS_DIR", next(iter(runs.values()))[1].source_path.parent)
    return {eid: {"experiment_id": eid} for eid in runs}


def test_ground_truth_vs_control(runs, monkeypatch: pytest.MonkeyPatch) -> None:
    index = _patch_dirs(monkeypatch, runs)
    for eid in ("t-spoof", "t-inject"):
        d, c = runs[eid]
        ck = va.Checks()
        res = va.check_ground_truth(d, c, index, va.check_labels(d, c, ck), ck)
        assert ck.ok, ck.items
        assert res["steps_differing_from_control"] == 0
    d, c = runs["t-ctrl"]
    ck = va.Checks()
    res = va.check_ground_truth(d, c, index, va.check_labels(d, c, ck), ck)
    assert ck.ok, ck.items
    assert res["forced_steps"] == DUR // 10 and res["first_differing_step"] >= START // 10


def test_control_vs_baseline(runs) -> None:
    d, c = runs["t-control"]  # real Part 1 baseline-001 (same config, seed 1001), compared over 2 h
    ck = va.Checks()
    res = va.check_ground_truth(d, c, {}, va.check_labels(d, c, ck), ck)
    assert ck.ok, ck.items
    assert res["identical_to_baseline_steps"] == 720


def test_ground_truth_flag_must_be_declared(runs, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    index = _patch_dirs(monkeypatch, runs)
    d, c = runs["t-ctrl"]
    d2 = tmp_path / "t-ctrl"
    import shutil
    shutil.copytree(d, d2)
    m = json.loads((d2 / "metadata.json").read_text(encoding="utf-8"))
    m["ground_truth_modified"] = False  # hiding the modification is caught
    (d2 / "metadata.json").write_text(json.dumps(m), encoding="utf-8")
    ck = va.Checks()
    va.check_ground_truth(d2, c, index, va.check_labels(d2, c, ck), ck)
    assert any(i["check"] == "gt_flag" and not i["ok"] for i in ck.items)


def test_spoofing_that_changes_ground_truth_is_caught(runs, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    index = _patch_dirs(monkeypatch, runs)
    d, c = runs["t-spoof"]
    d2 = tmp_path / "t-spoof"
    import shutil
    shutil.copytree(d, d2)
    lines = (d2 / "ground_truth.csv").read_text(encoding="utf-8").splitlines()
    h = lines[0].split(",")
    row = lines[400].split(",")
    i = h.index("true_temperature_c")
    row[i] = str(float(row[i]) + 0.5)
    lines[400] = ",".join(row)
    (d2 / "ground_truth.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    ck = va.Checks()
    res = va.check_ground_truth(d2, c, index, va.check_labels(d2, c, ck), ck)
    assert not ck.ok and res["steps_differing_from_control"] == 1


def test_plot_experiment_offline(runs, tmp_path: Path) -> None:
    for eid in ("t-control", "t-ctrl"):
        d, _ = runs[eid]
        out = plot(d, tmp_path / f"{eid}.png", split="development")
        assert out.exists() and out.stat().st_size > 20_000
