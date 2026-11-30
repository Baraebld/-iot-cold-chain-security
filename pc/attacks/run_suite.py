"""Run attack experiments, each REPEATED, then verify and compare (Task 2.2).

For each experiment id:
  run 1 -> datasets/attacks/<id>/                        (run_id = <id>)
  run 2 -> datasets/attacks/repeats/<id>.r2/             (run_id = <id>.r2; gitignored)
  each run: pc.attacks.verify_attack (|reported - true|, Pi DB vs sent_messages.jsonl)
  then:     pc.attacks.compare_runs run1 run2            (identical results with the same seed?)
Writes a summary to experiments/results/attacks/<name>.md and .json.

    python -m pc.attacks.run_suite --name spoofing spoof-const-plausible-sub spoof-offset-sub
    python -m pc.attacks.run_suite --name spoofing --glob "spoof-*"
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from pc.attacks.compare_runs import compare
from pc.attacks.experiment import EXPERIMENTS_DIR, load_experiment
from pc.attacks.verify_attack import verify
from pc.attacks.verify_controller import verify_controller
from pc.attacks.verify_replay import verify_replay
from shared.config_loader import REPO_ROOT
from shared.timeutil import utc_now_iso

OUT_ROOT = REPO_ROOT / "datasets" / "attacks"
RESULTS = REPO_ROOT / "experiments" / "results" / "attacks"
VERIFIERS = {"replay": verify_replay, "controller_manipulation": verify_controller}  # attack type -> verifier (default: pc.attacks.verify_attack.verify)


def run_once(eid: str, run_id: str, out_root: Path, offline: bool = False) -> Path:
    cmd = [sys.executable, "-m", "pc.attacks.attack_runner", eid, "--run-id", run_id, "--out-root", str(out_root),
           "--overwrite", "--log-level", "WARNING"] + (["--no-mqtt"] if offline else [])
    rc = subprocess.run(cmd, cwd=REPO_ROOT).returncode
    if rc != 0:
        raise RuntimeError(f"attack_runner failed for {run_id} (exit {rc})")
    return out_root / run_id


def row(run1: Path, eid: str, runs: list[dict[str, Any]], identical: bool, compare_lines: list[str]) -> dict[str, Any]:
    meta = json.loads((run1 / "metadata.json").read_text(encoding="utf-8"))
    e = runs[0]["effect"]
    a = e["abs_reported_minus_true_c"]
    p = meta["attack"]["params"]
    return {
        "experiment_id": eid, "mode": meta["attack"]["mode"], "variant": p.get("variant") or " / ".join(f"{k} {p[k]}" for k in ("report", "energy") if k in p) or "-",
        "value": p.get("value_c", p.get("offset_c")), "drift_c_per_h": p.get("drift_c_per_h"),
        "sequence": ("device's" if meta["attack"]["mode"] != "inject"
                     else "captured (old)" if meta["attack"]["type"] == "replay" else p.get("sequence")),
        "faults": [f["type"] for f in meta.get("scenario_faults", [])],
        "spoofed_sent": e["spoofed_messages_sent"],
        "pi": [{"matched": r["pi_db"]["matched"], "sent": r["pi_db"]["sent_published"], "missing": r["pi_db"]["missing"],
                "extra": r["pi_db"]["extra"], "per_source": r["pi_db"]["per_source"], "match": r["pi_db"]["match"]}
               for r in runs if r["pi_db"] is not None],
        "abs_err_mean_c": a.get("mean"), "abs_err_max_c": a.get("max"),
        "true_in_window_c": e["true_temperature_in_window_c"], "spoofed_c": e["spoofed_values_c"],
        "minutes_above_limit": e["minutes_true_above_limit_in_window"],
        "minutes_hidden": e["minutes_true_above_limit_hidden_on_primary"],
        "repeat_identical": identical, "compare": compare_lines, "summary": runs[0]["summary"],
    }


def render(name: str, rows: list[dict[str, Any]]) -> str:
    L = [f"# Attack suite `{name}`: results", "",
         f"Generated {utc_now_iso()} by `pc/attacks/run_suite.py`. All data **SIMULATED**. Each experiment ran twice "
         "with the same config and seed (run 1 in `datasets/attacks/<id>/`, run 2 in `datasets/attacks/repeats/<id>.r2/`).",
         "",
         "| experiment | mode | variant | sequence | attack msgs | Pi DB match run 1 / run 2 (matched/sent) | "
         "abs(reported−true) mean / max [K] | true in window [°C] | spoofed [°C] | min > 8 °C (hidden) | repeat identical |",
         "|---|---|---|---|---:|---|---|---|---|---|---|"]
    for r in rows:
        v = r["variant"] + (f" {r['value']:g}" if r["value"] is not None else "") + \
            (f", {r['drift_c_per_h']:g} K/h" if r["drift_c_per_h"] is not None else "")
        if r["faults"]:
            v += " + fault: " + ", ".join(r["faults"])
        pi = "not checked (offline)" if not r["pi"] else " / ".join(f"{'✔' if x['match'] else '✘'} {x['matched']}/{x['sent']}" for x in r["pi"])
        err = ("–" if r["abs_err_mean_c"] is None  # attack does not touch the primary temperature
               else f"{r['abs_err_mean_c']:.3f} / {r['abs_err_max_c']:.3f}")
        sp = f"{r['spoofed_c']['min']:.2f}–{r['spoofed_c']['max']:.2f}" if r["spoofed_c"] else "–"
        L.append(f"| {r['experiment_id']} | {r['mode']} | {v} | {r['sequence']} | {r['spoofed_sent']} | {pi} | "
                 f"{err} | {r['true_in_window_c']['min']:.2f}–{r['true_in_window_c']['max']:.2f} | {sp} | "
                 f"{r['minutes_above_limit']:.0f} ({r['minutes_hidden']:.0f}) | {'✔' if r['repeat_identical'] else '✘'} |")
    L += ["", "## Findings (run 1)", ""] + [f"* **{r['experiment_id']}**: {r.get('summary', '')}" for r in rows]
    L += ["", "Pi DB match = every published message (simulator and attacker) found in the Pi DB with identical "
          "payload fields (incl. timestamp and sequence), and nothing extra for that run_id and time window.", ""]
    return "\n".join(L) + "\n"


def _verified(run_dir: Path) -> dict[str, Any] | None:
    p = run_dir / "attack_verification.json"
    if not p.exists():
        return None
    v = json.loads(p.read_text(encoding="utf-8"))
    return v if (v.get("pi_db") or {}).get("match") else None


def _save(name: str, rows: list[dict[str, Any]]) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{name}.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8", newline="\n")
    (RESULTS / f"{name}.md").write_text(render(name, rows), encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("experiments", nargs="*")
    ap.add_argument("--glob", help="experiment ids matching this pattern in experiments/configurations/attacks/")
    ap.add_argument("--name", required=True, help="suite name for the summary files")
    ap.add_argument("--pi-host", default="coldpi")
    ap.add_argument("--offline", action="store_true",
                    help="no MQTT, no Pi DB check: only the same-seed repeat check (output under --out-root)")
    ap.add_argument("--out-root", default=str(OUT_ROOT), help="run 1 goes here, run 2 under <out-root>/repeats")
    ap.add_argument("--reuse-verified", action="store_true",
                    help="do not re-run a run whose attack_verification.json already shows a Pi DB match "
                         "(e.g. after an interrupted suite); the run-1 vs run-2 comparison is always redone")
    args = ap.parse_args(argv)
    ids = list(args.experiments) + ([p.stem for p in sorted(EXPERIMENTS_DIR.glob(f"{args.glob}.yaml"))] if args.glob else [])
    if not ids:
        ap.error("no experiments given")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    rows = []
    for eid in ids:
        print(f"== {eid}", flush=True)
        runs, dirs = [], []
        out_root = Path(args.out_root)
        check = VERIFIERS.get(load_experiment(EXPERIMENTS_DIR / f"{eid}.yaml").attack.type, verify)
        for run_id, root in ((eid, out_root), (f"{eid}.r2", out_root / "repeats")):
            d = root / run_id
            v = _verified(d) if args.reuse_verified else None
            if v is None:
                d = run_once(eid, run_id, root, args.offline)
                v = check(d, args.pi_host, with_pi=not args.offline)
            else:
                print(f"   {run_id}: reused (verified {v['verified_utc']})", flush=True)
            print(f"   {run_id}: {v['summary']}", flush=True)
            runs.append(v)
            dirs.append(d)
        ok, lines = compare(dirs[0], dirs[1])
        print("   repeat: " + ("IDENTICAL" if ok else "DIFFERENT: " + " | ".join(lines)), flush=True)
        rows.append(row(dirs[0], eid, runs, ok, lines))
        _save(args.name, rows)  # after every experiment, so an interruption keeps what is done
    good = all(r["repeat_identical"] and all(x["match"] for x in r["pi"]) for r in rows)
    print(f"summary: {RESULTS / (args.name + '.md')}\nALL OK" if good else "SOME CHECKS FAILED", flush=True)
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
