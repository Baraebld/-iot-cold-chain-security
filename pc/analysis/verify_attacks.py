"""Verify the labeled attack dataset (Task 2.5, the Part 2 gate).

Builds datasets/attacks/index.csv from the experiment configs (their `dataset:` section) and checks every
listed experiment from the files on disk; no Pi access is needed (the Pi DB export saved by the run's
verification step is compared offline):

  files        run completed, all files present, data labelled SIMULATED, config copy == experiment config
  labels       attacker messages were sent iff the run is an attack, all of them inside the labelled
               interval; attack type / mode / topics in labels.csv == metadata; window steps consistent
  honest       every device-path report (reported_* columns of ground_truth.csv) == the true device value
               outside the attack window, and on non-target topics everywhere
  control      attack and control share simulation config, seed and scenario faults; ground truth:
               spoofing / replay == control, controller manipulation == control up to the forced defrost and
               forced exactly in the attacked steps; control == its Part 1 baseline (up to a scenario fault)
  gt_flag      metadata ground_truth_modified is true ONLY for controller manipulation
  pi_db        Pi DB rows (received/ export) == published messages in sent_messages.jsonl, nothing missing or extra
  repeat       run 2 (datasets/attacks/repeats/<id>.r2, gitignored) identical, if present
  split        evaluation seeds / captures / controls never shared with development

Then it fills metadata.json -> observed_effect (and `dataset`) for each experiment and writes
experiments/results/attacks/verification.md / .json. Exit code 0 only if every check passes. SIMULATED data.

    python -m pc.analysis.verify_attacks                 # all experiments in the index
    python -m pc.analysis.verify_attacks --only spoof-offset-sub control-001
    python -m pc.analysis.verify_attacks --plots          # also (re)draw experiments/results/attacks/plots/
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

from pc.attacks.compare_runs import compare
from pc.attacks.experiment import EXPERIMENTS_DIR, ExperimentConfig, load_experiment
from pc.attacks.verify_attack import ATTACK_SOURCES, COLD_CHAIN_LIMIT_C, load_labels, load_sent, match_received
from pc.tools.compare_ground_truth import rows as gt_rows
from shared.config_loader import REPO_ROOT
from shared.timeutil import utc_now_iso

DATASET_DIR = REPO_ROOT / "datasets" / "attacks"
BASELINE_DIR = REPO_ROOT / "datasets" / "baseline"
RESULTS = REPO_ROOT / "experiments" / "results" / "attacks"
GT_MODIFYING_TYPES = ("controller_manipulation",)
# reported_* column -> (model column, decimals the device publishes)
REPORTED = {"reported_temperature_c": ("measured_temperature_c", 3), "reported_compressor": ("compressor_actual", 0),
            "reported_defrost": ("defrost_actual", 0), "reported_power_w": ("power_w", 2),
            "reported_energy_wh_cumulative": ("energy_wh_cumulative", 4)}
TOPIC_OF = {"reported_temperature_c": "primary", "reported_compressor": "controller", "reported_defrost": "controller",
            "reported_power_w": "energy", "reported_energy_wh_cumulative": "energy"}
INDEX_FIELDS = ["experiment_id", "split", "role", "control", "baseline", "attack_type", "mode", "variant",
                "target_topics", "attack_start_sim_s", "attack_end_sim_s", "scenario_faults", "ground_truth_modified",
                "simulation_config", "seed", "duration_h", "experiment_config", "description"]


# --------------------------------------------------------------------------- index

def _variant(params: dict[str, Any]) -> str:
    keys = ("variant", "value_c", "offset_c", "drift_c_per_h", "noise_std_c", "sequence", "report", "energy",
            "capture_id")
    return "; ".join(f"{k}={params[k]}" for k in keys if k in params)


def build_index() -> list[dict[str, Any]]:
    rows = []
    for p in sorted(EXPERIMENTS_DIR.glob("*.yaml")):
        c = load_experiment(p)
        if not c.dataset:
            continue
        d, a = c.dataset, c.attack
        rows.append({
            "experiment_id": c.experiment_id, "split": d["split"], "role": d["role"], "control": d["control"] or "",
            "baseline": d["baseline"] or "", "attack_type": a.type, "mode": a.mode, "variant": _variant(a.params),
            "target_topics": " ".join(a.target_topics), "attack_start_sim_s": a.start_offset_s,
            "attack_end_sim_s": a.start_offset_s + a.duration_s,
            "scenario_faults": " ".join(f"{f.type}@{f.start_offset_s:g}+{f.duration_s:g}s" for f in c.faults),
            "ground_truth_modified": a.type in GT_MODIFYING_TYPES,
            "simulation_config": c.sim_config_path.relative_to(REPO_ROOT).as_posix(), "seed": c.params.seed,
            "duration_h": c.duration_s / 3600, "experiment_config": p.relative_to(REPO_ROOT).as_posix(),
            "description": " ".join(c.description.split()),
        })
    order = {"development": 0, "evaluation": 1}
    rows.sort(key=lambda r: (order[r["split"]], r["role"] != "control", r["attack_type"], r["experiment_id"]))
    return rows


def write_index(rows: list[dict[str, Any]], path: Path = DATASET_DIR / "index.csv") -> Path:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=INDEX_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return path


# --------------------------------------------------------------------------- checks

class Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(self, name: str, ok: bool, detail: str) -> bool:
        self.items.append({"check": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    @property
    def ok(self) -> bool:
        return all(i["ok"] for i in self.items)


def _meta(run_dir: Path) -> dict[str, Any]:
    return json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))


def check_files(run_dir: Path, cfg: ExperimentConfig, ck: Checks) -> bool:
    need = ["metadata.json", "ground_truth.csv", "labels.csv", "sent_messages.jsonl", "attack_verification.json",
            "config/experiment.yaml", "received"]
    missing = [f for f in need if not (run_dir / f).exists()]
    if not ck.add("files", not missing, f"missing {missing}" if missing else "all files present"):
        return False
    m = _meta(run_dir)
    same_cfg = (run_dir / "config" / "experiment.yaml").read_bytes() == cfg.source_path.read_bytes()
    good = m.get("completed") is True and "simulated" in str(m.get("data_origin", "")).lower() and same_cfg \
        and m["run_id"] == cfg.experiment_id
    return ck.add("files", good, f"completed={m.get('completed')}, data_origin={m.get('data_origin')!r}, "
                                 f"config copy identical to {cfg.source_path.name}: {same_cfg}")


def check_labels(run_dir: Path, cfg: ExperimentConfig, ck: Checks) -> dict[str, Any]:
    m, labels, sent = _meta(run_dir), load_labels(run_dir), load_sent(run_dir)
    att = [r for r in labels if r["label"] == "attack"]
    if not ck.add("labels", len(att) == 1, f"{len(att)} attack label rows"):
        return {}
    a = att[0]
    first, last = int(a["first_attacked_step"]), int(a["last_attacked_step"])
    s0, s1 = float(a["start_sim_s"]), float(a["end_sim_s"])
    same = (a["attack_type"] == m["attack"]["type"] == cfg.attack.type and a["mode"] == m["attack"]["mode"]
            and a["target_topics"].split(";") == list(cfg.attack.target_topics)
            and abs(s0 - cfg.attack.start_offset_s) < 1e-6 and int(a["attacked_steps"]) == last - first + 1)
    ck.add("labels", same, f"label row {a['attack_type']}/{a['mode']} topics {a['target_topics']} steps {first}-{last} "
                           f"({a['attacked_steps']}) sim {s0:g}-{s1:g} s consistent with metadata/config: {same}")
    attacker = [r for r in sent if r["source"] in ATTACK_SOURCES]
    by_src = Counter(r["source"] for r in attacker)
    active_steps = {r["step"] for r in sent if r.get("attack_active")}
    outside = [r for r in attacker if not (first <= r["step"] <= last and s0 <= r["sim_time_s"] < s1 + 1e-9)]
    null = cfg.attack.type == "null_attack"
    sent_ok = (not attacker) if null else bool(attacker)
    ck.add("labels", sent_ok and not outside and active_steps <= set(range(first, last + 1)),
           f"attacker messages {dict(by_src) or 0} ({'control: must be 0' if null else 'attack: must be > 0'}); "
           f"outside the labelled interval: {len(outside)}; steps flagged attack_active outside it: "
           f"{len(active_steps - set(range(first, last + 1)))}")
    return {"first": first, "last": last, "start_s": s0, "end_s": s1, "attacker_messages": dict(by_src),
            "attacked_steps": last - first + 1}


def check_honest(run_dir: Path, cfg: ExperimentConfig, win: dict[str, Any], ck: Checks) -> dict[str, Any]:
    g = pd.read_csv(run_dir / "ground_truth.csv").set_index("step")
    if not ck.add("honest", all(c in g.columns for c in REPORTED), "reported_* columns present"):
        return {}
    inside = g.index.to_series().between(win["first"], win["last"])
    targets = set(cfg.attack.target_topics) if cfg.attack.type != "null_attack" else set()
    out: dict[str, Any] = {}
    bad_total = 0
    for rep, (act, nd) in REPORTED.items():
        diff = g[rep].isna() | (g[rep].round(nd) != g[act].round(nd))
        scope = ~inside if TOPIC_OF[rep] in targets else pd.Series(True, index=g.index)
        bad = int((diff & scope).sum())
        bad_total += bad
        out[rep] = {"mismatched_steps_in_window": int((diff & inside).sum()), "mismatched_steps_checked_scope": bad,
                    "scope": "outside window" if TOPIC_OF[rep] in targets else "all steps (topic not attacked)"}
    ck.add("honest", bad_total == 0,
           f"device-path reports == true device values outside the window (and on non-target topics everywhere): "
           f"{bad_total} mismatching cells")
    return out


def _gt(run_dir: Path) -> list[list[str]]:
    return gt_rows(run_dir, drop_reported=True)


def _first_forced(rows: list[list[str]]) -> int | None:
    i = rows[0].index("defrost_source")
    return next((int(r[0]) for r in rows[1:] if "forced" in r[i]), None)


def _first_fault_step(rows: list[list[str]], run_dir: Path) -> int | None:
    """First step changed by a scenario fault: a forced defrost in ground truth, or the first step of a
    scenario_fault label (short_cycle leaves no defrost_source mark)."""
    steps = [s for s in [_first_forced(rows)] if s is not None]
    steps += [int(r["first_attacked_step"]) for r in load_labels(run_dir)
              if r["label"] == "scenario_fault" and r.get("first_attacked_step") not in (None, "")]
    return min(steps) if steps else None


def check_ground_truth(run_dir: Path, cfg: ExperimentConfig, index: dict[str, dict[str, Any]],
                       win: dict[str, Any], ck: Checks) -> dict[str, Any]:
    m = _meta(run_dir)
    res: dict[str, Any] = {}
    gt_mod = cfg.attack.type in GT_MODIFYING_TYPES
    flag = m.get("ground_truth_modified")
    ovr = [r for r in load_labels(run_dir) if r["label"] == "ground_truth_override"]
    ck.add("gt_flag", flag is gt_mod and bool(ovr) == gt_mod,
           f"metadata ground_truth_modified={flag}, ground_truth_override label rows={len(ovr)} "
           f"(expected {gt_mod}: only controller manipulation may change ground truth)")
    me = _gt(run_dir)
    if cfg.dataset["role"] == "control":
        base = BASELINE_DIR / (cfg.dataset["baseline"] or "")
        if not ck.add("control", (base / "ground_truth.csv").exists(), f"Part 1 baseline {base.name} on disk"):
            return res
        b = _gt(base)
        upto = _first_fault_step(me, run_dir)
        n = min(len(me), len(b)) - 1 if upto is None else upto - 1
        same = me[0] == b[0] and me[1:n + 1] == b[1:n + 1]
        res["identical_to_baseline_steps"] = n
        ck.add("control", same, f"ground truth == Part 1 {base.name} for steps 1-{n}"
                                + ("" if upto is None else f" (scenario fault changes the state from step {upto})"))
        return res
    ctl_id = cfg.dataset["control"]
    ctl_dir = DATASET_DIR / ctl_id
    if not ck.add("control", ctl_id in index and (ctl_dir / "ground_truth.csv").exists(),
                  f"control {ctl_id} listed and on disk"):
        return res
    ctl_cfg = load_experiment(EXPERIMENTS_DIR / f"{ctl_id}.yaml")
    mine, theirs = m["simulation"], _meta(ctl_dir)["simulation"]
    faults = lambda c: [(f.type, f.start_offset_s, f.duration_s) for f in c.faults]  # noqa: E731
    same_setup = (mine["config"] == theirs["config"] and mine["seed"] == theirs["seed"]
                  and mine["dt_s"] == theirs["dt_s"] and faults(cfg) == faults(ctl_cfg)
                  and ctl_cfg.dataset["split"] == cfg.dataset["split"])
    ck.add("control", same_setup, f"same simulation config ({mine['config']}), seed ({mine['seed']}), dt, scenario "
                                  f"faults and split as control {ctl_id}: {same_setup}")
    c = _gt(ctl_dir)
    n = min(len(me), len(c)) - 1
    diff_steps = [int(me[i][0]) for i in range(1, n + 1) if me[i] != c[i]]
    res.update({"compared_steps": n, "steps_differing_from_control": len(diff_steps),
                "first_differing_step": diff_steps[0] if diff_steps else None})
    if not gt_mod:
        ck.add("control", not diff_steps, f"ground truth == control {ctl_id} for all {n} common steps "
                                          f"({len(diff_steps)} differ)")
    else:
        h = me[0]
        forced = [int(r[0]) for r in me[1:] if "forced" in r[h.index("defrost_source")]
                  and int(r[0]) not in _fault_steps(ctl_dir)]
        exact = forced == list(range(win["first"], win["last"] + 1))
        before_ok = not diff_steps or diff_steps[0] >= win["first"]
        res["forced_steps"] = len(forced)
        ck.add("control", exact and before_ok and bool(diff_steps),
               f"ground truth == control {ctl_id} before the attack (first difference at step "
               f"{diff_steps[0] if diff_steps else None}, window starts {win['first']}); forced defrost exactly in "
               f"the {win['attacked_steps']} attacked steps: {exact}; ground truth differs in {len(diff_steps)} steps")
    return res


def _fault_steps(run_dir: Path) -> set[int]:
    r = _gt(run_dir)
    i = r[0].index("defrost_source")
    return {int(x[0]) for x in r[1:] if "forced" in x[i]}


def check_pi(run_dir: Path, ck: Checks) -> dict[str, Any]:
    v = json.loads((run_dir / "attack_verification.json").read_text(encoding="utf-8"))
    online = (v.get("pi_db") or {}).get("match") is True
    r = match_received(run_dir)
    ck.add("pi_db", online and r["match"],
           f"Pi DB export vs sent log: {r['matched']}/{r['sent_published']} matched, {r['missing']} missing, "
           f"{r['extra']} extra (per source {r['per_source']}); online check at run time: {online}")
    return {k: r[k] for k in ("sent_published", "matched", "missing", "extra", "per_source", "run_ids_published")}


def check_repeat(eid: str, ck: Checks) -> str:
    r2 = DATASET_DIR / "repeats" / f"{eid}.r2"
    if not (r2 / "metadata.json").exists():
        ck.items.append({"check": "repeat", "ok": True, "detail": "run 2 not on disk (gitignored): skipped"})
        return "not checked"
    ok, lines = compare(DATASET_DIR / eid, r2)
    ck.add("repeat", ok, "run 2 identical (same seed)" if ok else " | ".join(lines))
    return "identical" if ok else "DIFFERENT"


def check_split(index: list[dict[str, Any]]) -> Checks:
    ck = Checks()
    seeds = {s: {int(r["seed"]) for r in index if r["split"] == s} for s in ("development", "evaluation")}
    shared = seeds["development"] & seeds["evaluation"]
    ck.add("split", not shared, f"seeds development {sorted(seeds['development'])}, evaluation "
                                f"{sorted(seeds['evaluation'])}, shared {sorted(shared)}")
    with (BASELINE_DIR / "index.csv").open(encoding="utf-8", newline="") as fh:
        base_split = {r["run_id"]: r["split"] for r in csv.DictReader(fh)}
    by_id = {r["experiment_id"]: r for r in index}
    for r in index:
        if r["role"] == "control":
            ck.add("split", base_split.get(r["baseline"]) == r["split"],
                   f"{r['experiment_id']}: baseline {r['baseline']} is {base_split.get(r['baseline'])}")
        else:
            ctl = by_id.get(r["control"])
            ck.add("split", ctl is not None and ctl["split"] == r["split"] and ctl["role"] == "control",
                   f"{r['experiment_id']}: control {r['control']} listed, same split")
        cap = next((x.split("=", 1)[1] for x in r["variant"].split("; ") if x.startswith("capture_id=")), None)
        if cap:
            cm = json.loads((DATASET_DIR / "captures" / f"{cap}.meta.json").read_text(encoding="utf-8"))
            src = cm["source"]["run_id"]
            ck.add("split", base_split.get(src) == r["split"],
                   f"{r['experiment_id']}: capture {cap} recorded from {src} ({base_split.get(src)})")
    return ck


# --------------------------------------------------------------------------- observed effect

def _effect_summary(run_dir: Path, cfg: ExperimentConfig, win: dict[str, Any], honest: dict[str, Any],
                    gt: dict[str, Any], pi: dict[str, Any]) -> dict[str, Any]:
    g = pd.read_csv(run_dir / "ground_truth.csv").set_index("step")
    ins = g.loc[win["first"]:win["last"]]
    dt_min = float(g["sim_time_s"].diff().median()) / 60
    t = ins["true_temperature_c"]
    hot = t > COLD_CHAIN_LIMIT_C
    rep = ins["reported_temperature_c"]
    hidden = hot & (rep <= COLD_CHAIN_LIMIT_C)
    err = (rep - t).abs()
    measured: dict[str, Any] = {
        "attack_window_sim_h": [win["start_s"] / 3600, win["end_s"] / 3600], "attacked_steps": win["attacked_steps"],
        "attacker_messages": win["attacker_messages"],
        "true_temperature_in_window_c": {"min": round(float(t.min()), 3), "max": round(float(t.max()), 3)},
        "minutes_true_above_8c_in_window": round(float(hot.sum() * dt_min), 1),
        "minutes_true_above_8c_hidden_on_primary": round(float(hidden.sum() * dt_min), 1),
        "device_path_primary_minus_true_abs_c": {"mean": round(float(err.mean()), 3), "max": round(float(err.max()), 3)},
        "device_path_mismatch_steps_in_window": {k: v["mismatched_steps_in_window"] for k, v in honest.items()},
        "ground_truth_vs_control": gt, "pi_db": {k: pi[k] for k in ("matched", "sent_published", "missing", "extra")},
    }
    typ, n_att = cfg.attack.type, sum(win["attacker_messages"].values())
    head = f"{win['attacked_steps']} attacked steps, {n_att} attacker messages ({', '.join(win['attacker_messages']) or 'none'})"
    if typ == "null_attack":
        s = (f"control: no attacker message; every report equals the true device value; ground truth == Part 1 "
             f"baseline for {gt.get('identical_to_baseline_steps')} steps")
    elif typ in GT_MODIFYING_TYPES:
        mm = measured["device_path_mismatch_steps_in_window"]
        s = (f"{head}; GROUND TRUTH MODIFIED: forced defrost in {gt.get('forced_steps')} steps, true temperature "
             f"{t.iloc[0]:.2f} -> {t.max():.2f} C ({measured['minutes_true_above_8c_in_window']:.0f} min > 8 C in the "
             f"window); reported vs actual mismatching steps: compressor {mm['reported_compressor']}, defrost "
             f"{mm['reported_defrost']}, power {mm['reported_power_w']}; primary honest "
             f"(|err| max {err.max():.3f} K = sensor noise)")
    else:
        s = (f"{head}; device-path primary - true: mean {err.mean():.2f} / max {err.max():.2f} K; true "
             f"{t.min():.2f}-{t.max():.2f} C in the window, {measured['minutes_true_above_8c_in_window']:.0f} min > 8 C, "
             f"{measured['minutes_true_above_8c_hidden_on_primary']:.0f} min of it hidden on the device path; "
             f"ground truth == control ({gt.get('compared_steps')} steps)")
    av = json.loads((run_dir / "attack_verification.json").read_text(encoding="utf-8"))
    extra = (av.get("attack_specific") or {}).get("summary")
    return {"summary": s, "attack_specific": extra, "measured": measured}


# --------------------------------------------------------------------------- main

def verify_experiment(row: dict[str, Any], index: dict[str, dict[str, Any]], with_repeat: bool = True) -> dict[str, Any]:
    eid = row["experiment_id"]
    run_dir = DATASET_DIR / eid
    cfg = load_experiment(EXPERIMENTS_DIR / f"{eid}.yaml")
    ck = Checks()
    out: dict[str, Any] = {"experiment_id": eid, "split": row["split"], "role": row["role"],
                           "attack_type": row["attack_type"]}
    if not (run_dir / "metadata.json").exists():
        ck.add("files", False, f"{run_dir} not found: run the experiment first")
        return {**out, "ok": False, "checks": ck.items}
    if not check_files(run_dir, cfg, ck):
        return {**out, "ok": False, "checks": ck.items}
    win = check_labels(run_dir, cfg, ck)
    honest = check_honest(run_dir, cfg, win, ck) if win else {}
    gt = check_ground_truth(run_dir, cfg, index, win, ck) if win else {}
    pi = check_pi(run_dir, ck)
    out["repeat"] = check_repeat(eid, ck) if with_repeat else "not checked"
    if win and honest:
        eff = _effect_summary(run_dir, cfg, win, honest, gt, pi)
        meta = _meta(run_dir)
        meta["dataset"] = {k: row[k] or None for k in ("split", "role", "control", "baseline")}
        meta["observed_effect"] = {
            "status": "verified" if ck.ok else "CHECKS FAILED", "verified_utc": utc_now_iso(),
            "by": "pc/analysis/verify_attacks.py", "checks_passed": ck.ok, "summary": eff["summary"],
            "attack_specific": eff["attack_specific"], "measured": eff["measured"],
            "plot": f"experiments/results/attacks/plots/{eid}.png", "details": "attack_verification.json",
        }
        (run_dir / "metadata.json").write_text(json.dumps(meta, indent=2, default=str) + "\n", encoding="utf-8",
                                               newline="\n")
        out["summary"] = eff["summary"]
    return {**out, "ok": ck.ok, "checks": ck.items}


def render(results: list[dict[str, Any]], split_ck: Checks) -> str:
    n_ok = sum(r["ok"] for r in results)
    L = ["# Attack dataset verification (Task 2.5)", "",
         f"Generated {utc_now_iso()} by `pc/analysis/verify_attacks.py`. All data **SIMULATED**. "
         f"{n_ok}/{len(results)} experiments pass every check; split checks: "
         f"{'pass' if split_ck.ok else 'FAIL'}.", "",
         "| experiment | split | role | type | files | labels | honest | control | gt_flag | pi_db | repeat |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        st = {}
        for c in r["checks"]:
            st[c["check"]] = st.get(c["check"], True) and c["ok"]
        cell = lambda k: "–" if k not in st else ("✔" if st[k] else "✘")  # noqa: E731
        rep = "skipped" if r.get("repeat") == "not checked" else cell("repeat")
        L.append(f"| {r['experiment_id']} | {r['split']} | {r['role']} | {r['attack_type']} | {cell('files')} | "
                 f"{cell('labels')} | {cell('honest')} | {cell('control')} | {cell('gt_flag')} | {cell('pi_db')} | {rep} |")
    L += ["", "## Split", ""] + [f"* {'✔' if c['ok'] else '✘'} {c['detail']}" for c in split_ck.items]
    L += ["", "## Observed effect (written to each metadata.json)", ""]
    L += [f"* **{r['experiment_id']}**: {r.get('summary', '(not measured)')}" for r in results]
    fails = [(r["experiment_id"], c) for r in results for c in r["checks"] if not c["ok"]]
    if fails:
        L += ["", "## Failed checks", ""] + [f"* {e} / {c['check']}: {c['detail']}" for e, c in fails]
    L += ["", "Check definitions: see the module docstring of `pc/analysis/verify_attacks.py` and `docs/attacks.md`.", ""]
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", nargs="*", help="verify only these experiment ids (index and split are still checked)")
    ap.add_argument("--plots", action="store_true", help="also draw experiments/results/attacks/plots/<id>.png")
    ap.add_argument("--no-repeat", action="store_true", help="skip the run-1 vs run-2 comparison")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    index = build_index()
    print(f"index: {write_index(index).relative_to(REPO_ROOT).as_posix()} ({len(index)} experiments)")
    by_id = {r["experiment_id"]: r for r in index}
    split_ck = check_split(index)
    for c in split_ck.items:
        print(f"  split {'ok  ' if c['ok'] else 'FAIL'} {c['detail']}")
    todo = [by_id[e] for e in args.only] if args.only else index
    results = []
    for row in todo:
        r = verify_experiment(row, by_id, with_repeat=not args.no_repeat)
        results.append(r)
        print(f"{'PASS' if r['ok'] else 'FAIL'} {row['experiment_id']} [{row['split']}]", flush=True)
        for c in r["checks"]:
            if not c["ok"]:
                print(f"     ✘ {c['check']}: {c['detail']}")
        if args.plots and (DATASET_DIR / row["experiment_id"] / "metadata.json").exists():
            from pc.analysis.plot_experiment import plot
            plot(DATASET_DIR / row["experiment_id"], split=row["split"])
    if not args.only:
        RESULTS.mkdir(parents=True, exist_ok=True)
        (RESULTS / "verification.json").write_text(
            json.dumps({"split_checks": split_ck.items, "experiments": results}, indent=2) + "\n",
            encoding="utf-8", newline="\n")
        (RESULTS / "verification.md").write_text(render(results, split_ck), encoding="utf-8", newline="\n")
        print(f"report: {(RESULTS / 'verification.md').relative_to(REPO_ROOT).as_posix()}")
    good = split_ck.ok and all(r["ok"] for r in results)
    print("ALL CHECKS PASSED" if good else "SOME CHECKS FAILED")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
