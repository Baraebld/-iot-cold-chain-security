"""Data-quality report for baseline runs (Task 1.3) -> markdown + JSON.

Per run and topic it checks:
* completeness: published (run_metadata) vs received at the Pi, missing / duplicate sequences
* invalid messages that the Pi received during the run
* impossible values: schema ranges, 0/1 states, compressor and defrost both ON, power not one of
  the configured levels or not consistent with the reported states, energy decreasing or not
  equal to power x dt
* time: publish timestamps non-decreasing, sim_time_s = sequence x dt, receive order
* latency publish -> receive, raw and corrected for the measured Pi-PC clock offset
* reported (received) vs ground truth: identical apart from the measurement noise and rounding

    python -m pc.analysis.quality_check                         # all runs in datasets/baseline/index.csv
    python -m pc.analysis.quality_check datasets/integration/itest-001 --out-dir experiments/results/tmp
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pc.analysis.run_data import DEFAULT_INDEX, RunData, load_indexed_runs, load_run
from shared.config_loader import REPO_ROOT
from shared.timeutil import utc_now_iso

DEFAULT_OUT = REPO_ROOT / "experiments" / "results" / "baseline"
TEMP_SCHEMA = (-50.0, 80.0)
TEMP_PLAUSIBLE = (-30.0, 50.0)   # plausible for a refrigerator compartment
POWER_MAX = 5000.0


def sequence_check(df: pd.DataFrame) -> dict[str, Any]:
    seq = df["sequence"].to_numpy()
    if len(seq) == 0:
        return {"count": 0, "missing_count": 0, "duplicate_count": 0, "out_of_order": 0}
    uniq, counts = np.unique(seq, return_counts=True)
    full = np.arange(1, seq.max() + 1)
    missing = np.setdiff1d(full, uniq)
    return {
        "count": int(len(seq)),
        "first": int(seq.min()),
        "last": int(seq.max()),
        "missing_count": int(len(missing)),
        "missing_first": [int(x) for x in missing[:20]],
        "duplicate_count": int((counts > 1).sum()),
        "out_of_order": int((np.diff(seq) <= 0).sum()),  # in arrival (id) order
    }


def latency_stats(ms: np.ndarray) -> dict[str, float]:
    if len(ms) == 0:
        return {}
    q = np.percentile(ms, [50, 95, 99])
    return {"min_ms": float(ms.min()), "p50_ms": float(q[0]), "p95_ms": float(q[1]), "p99_ms": float(q[2]),
            "max_ms": float(ms.max()), "mean_ms": float(ms.mean())}


def check_run(rd: RunData) -> dict[str, Any]:
    dt = rd.dt_s
    en = rd.params["energy"]
    s, c, h = en["standby_power_w"], en["compressor_power_w"], en["defrost_heater_power_w"]
    levels = {round(s, 2), round(s + c, 2), round(s + h, 2)}
    published = rd.meta.get("published") or {}
    gt = rd.ground_truth.set_index("step")
    res: dict[str, Any] = {
        "run_id": rd.run_id, "split": rd.split, "data_origin": rd.meta.get("data_origin"),
        "attack": rd.meta.get("attack"), "reporter": rd.meta.get("reporter"),
        "completed": rd.meta.get("completed"), "steps": rd.meta.get("steps"),
        "ground_truth_rows": int(len(rd.ground_truth)), "sim_hours": len(rd.ground_truth) * dt / 3600,
        "speedup": rd.meta.get("speedup"), "seed": rd.meta.get("seed"),
        "acknowledged": rd.meta.get("acknowledged_total"), "unacknowledged": rd.meta.get("unacknowledged_total"),
        "invalid_received": int(len(rd.invalid)), "topics": {}, "issues": [],
    }
    offset = rd.clock_offset_s
    res["clock_offset_pi_minus_pc_s"] = offset
    if rd.clock:
        res["clock_offset_drift_s"] = (rd.clock["after"]["offset_pi_minus_pc_s"]
                                       - rd.clock["before"]["offset_pi_minus_pc_s"])
        res["clock_offset_uncertainty_s"] = max(rd.clock[k]["uncertainty_s"] for k in ("before", "after"))
    all_raw, all_corr = [], []
    wall_dt_ms = dt / rd.meta["speedup"] * 1000 if rd.meta.get("speedup") else None

    for key, df in rd.received.items():
        t: dict[str, Any] = {"published": int(published.get(key, 0)), **sequence_check(df)}
        t["count_matches_published"] = t["count"] == t["published"]
        by_seq = df.sort_values("sequence")
        ts = by_seq["timestamp_dt"]
        t["timestamp_decreasing"] = int((ts.diff().dt.total_seconds() < 0).sum())
        t["sim_time_mismatch"] = int((~np.isclose(by_seq["sim_time_s"], by_seq["sequence"] * dt)).sum())
        t["receive_time_decreasing"] = int((df["receive_dt"].diff().dt.total_seconds() < 0).sum())
        wall_gaps = ts.diff().dt.total_seconds().dropna() * 1000
        t["publish_interval_ms"] = {"expected": wall_dt_ms, "median": float(wall_gaps.median()) if len(wall_gaps) else None,
                                    "mean": float(wall_gaps.mean()) if len(wall_gaps) else None,
                                    "max": float(wall_gaps.max()) if len(wall_gaps) else None}
        raw = (df["receive_dt"] - df["timestamp_dt"]).dt.total_seconds().to_numpy() * 1000
        t["latency_raw"] = latency_stats(raw)
        all_raw.append(raw)
        if offset is not None:
            corr = raw - offset * 1000
            t["latency_corrected"] = latency_stats(corr)
            all_corr.append(corr)

        # impossible / out-of-range values, and equality with ground truth (by step == sequence)
        g = gt.reindex(by_seq["sequence"].to_numpy())
        v: dict[str, int] = {}
        eq: dict[str, Any] = {"unmatched_steps": int(g["sim_time_s"].isna().sum())}
        eq["sim_time_differs"] = int((~np.isclose(by_seq["sim_time_s"].to_numpy(), g["sim_time_s"].to_numpy())).sum())
        if key == "primary":
            x = by_seq["temperature_c"].to_numpy()
            v["temperature_outside_schema"] = int(((x < TEMP_SCHEMA[0]) | (x > TEMP_SCHEMA[1])).sum())
            v["temperature_implausible"] = int(((x < TEMP_PLAUSIBLE[0]) | (x > TEMP_PLAUSIBLE[1])).sum())
            v["temperature_nan"] = int(np.isnan(x).sum())
            meas = g["measured_temperature_c"].to_numpy()
            true = g["true_temperature_c"].to_numpy()
            eq["reported_ne_round_measured"] = int((np.abs(x - np.round(meas, 3)) > 1e-9).sum())
            eq["max_abs_reported_minus_measured_c"] = float(np.max(np.abs(x - meas)))
            resid = x - true
            eq["noise_reported_minus_true_c"] = {"mean": float(resid.mean()), "std": float(resid.std(ddof=1)),
                                                 "max_abs": float(np.abs(resid).max())}
            eq["noise_std_configured_c"] = rd.params["thermal"]["measurement_noise_std_c"]
        elif key == "controller":
            comp, dfr = by_seq["compressor_reported"].to_numpy(), by_seq["defrost_reported"].to_numpy()
            v["state_not_0_1"] = int((~np.isin(comp, [0, 1])).sum() + (~np.isin(dfr, [0, 1])).sum())
            v["compressor_and_defrost_both_on"] = int(((comp == 1) & (dfr == 1)).sum())
            eq["compressor_mismatch"] = int((comp != g["compressor_actual"].to_numpy()).sum())
            eq["defrost_mismatch"] = int((dfr != g["defrost_actual"].to_numpy()).sum())
        else:
            p, e = by_seq["power_w"].to_numpy(), by_seq["energy_wh_cumulative"].to_numpy()
            v["power_out_of_range"] = int(((p < 0) | (p > POWER_MAX)).sum())
            v["power_not_a_configured_level"] = int((~np.isin(np.round(p, 2), list(levels))).sum())
            de = np.diff(e, prepend=0.0)
            v["energy_decreasing"] = int((de < -1e-9).sum())
            v["energy_step_ne_power_dt"] = int((np.abs(de - p * dt / 3600) > 1e-3).sum())
            eq["power_mismatch"] = int((np.abs(p - np.round(g["power_w"].to_numpy(), 2)) > 1e-9).sum())
            eq["energy_mismatch"] = int((np.abs(e - np.round(g["energy_wh_cumulative"].to_numpy(), 4)) > 1e-9).sum())
        t["value_violations"] = v
        t["vs_ground_truth"] = eq
        res["topics"][key] = t

    # cross-topic: power must match the reported states of the same step
    ctrl = rd.received["controller"].set_index("sequence")
    enr = rd.received["energy"].set_index("sequence")
    j = ctrl.join(enr[["power_w"]], how="inner")
    expected_p = s + c * j["compressor_reported"] + h * j["defrost_reported"]
    res["power_inconsistent_with_states"] = int((np.abs(j["power_w"] - expected_p) > 1e-6).sum())
    res["power_levels_w"] = sorted(levels)
    res["latency_raw_all"] = latency_stats(np.concatenate(all_raw)) if all_raw else {}
    res["latency_corrected_all"] = latency_stats(np.concatenate(all_corr)) if all_corr else {}
    if all_corr:
        unc = res.get("clock_offset_uncertainty_s", 0) * 1000
        res["latency_corrected_below_minus_uncertainty"] = int((np.concatenate(all_corr) < -unc).sum())

    # verdict
    iss = res["issues"]
    if not res["completed"]:
        iss.append("run did not complete")
    if res["data_origin"] != "simulated" or res["attack"] is not None or res["reporter"] != "identity":
        iss.append("not a clean simulated baseline (attack/reporter metadata)")
    if res["invalid_received"]:
        iss.append(f"{res['invalid_received']} invalid message(s) received during the run")
    if res["power_inconsistent_with_states"]:
        iss.append("power inconsistent with reported states")
    for key, t in res["topics"].items():
        if not t["count_matches_published"]:
            iss.append(f"{key}: received {t['count']} != published {t['published']}")
        for name in ("missing_count", "duplicate_count", "timestamp_decreasing", "sim_time_mismatch"):
            if t[name]:
                iss.append(f"{key}: {name} = {t[name]}")
        for name, n in t["value_violations"].items():
            if n:
                iss.append(f"{key}: {name} = {n}")
        for name, n in t["vs_ground_truth"].items():
            if isinstance(n, int) and n:
                iss.append(f"{key}: {name} = {n}")
    res["pass"] = not iss
    return res


def _f(x: Any, nd: int = 1) -> str:
    return "–" if x is None else f"{x:.{nd}f}"


def render_markdown(results: list[dict[str, Any]]) -> str:
    L = ["# Baseline data-quality report (Task 1.3)", "",
         f"Generated {utc_now_iso()} by `pc/analysis/quality_check.py`. All data is **SIMULATED** (normal operation, "
         "no attacks). Received = what the Pi ingestion stored. Ground truth = `ground_truth.csv`.", "",
         "## Summary", "",
         "| run | split | sim h | published | received | missing seq | dup seq | invalid rx | impossible values | "
         "≠ ground truth | latency p50 / p99 / max [ms]* | result |",
         "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|"]
    for r in results:
        tp = r["topics"].values()
        viol = sum(sum(t["value_violations"].values()) for t in tp) + r["power_inconsistent_with_states"]
        mism = sum(n for t in tp for n in t["vs_ground_truth"].values() if isinstance(n, int))
        lat = r["latency_corrected_all"] or r["latency_raw_all"]
        L.append(f"| {r['run_id']} | {r['split'] or '–'} | {r['sim_hours']:g} | {sum(t['published'] for t in tp)} | "
                 f"{sum(t['count'] for t in tp)} | {sum(t['missing_count'] for t in tp)} | "
                 f"{sum(t['duplicate_count'] for t in tp)} | {r['invalid_received']} | {viol} | {mism} | "
                 f"{_f(lat.get('p50_ms'))} / {_f(lat.get('p99_ms'))} / {_f(lat.get('max_ms'))} | "
                 f"{'**PASS**' if r['pass'] else '**FAIL**'} |")
    L += ["", "\\* publish→receive latency corrected for the measured Pi−PC clock offset (see below). "
          "'impossible values' counts every value-rule violation, including power inconsistent with the reported states.", ""]
    for r in results:
        L += [f"## {r['run_id']} ({r['split'] or 'no split'})", "",
              f"Seed {r['seed']}, {r['sim_hours']:.0f} sim-h, speedup {r['speedup']:g}, {r['ground_truth_rows']} ground-truth "
              f"steps. Broker acks {r['acknowledged']}, unacked {r['unacknowledged']}. Reporter `{r['reporter']}`, "
              f"attack `{r['attack']}`, data origin `{r['data_origin']}`.", ""]
        if r.get("clock_offset_pi_minus_pc_s") is not None:
            L += [f"Clock offset Pi − PC: {r['clock_offset_pi_minus_pc_s'] * 1000:+.1f} ms (drift over run "
                  f"{r['clock_offset_drift_s'] * 1000:+.1f} ms, uncertainty ±{r['clock_offset_uncertainty_s'] * 1000:.1f} ms). "
                  "The PC clock is ahead, so the raw latency (Pi receive − PC timestamp) is negative.", ""]
        L += ["| check | primary | controller | energy |", "|---|---:|---:|---:|"]
        T = r["topics"]
        def row(label: str, fn: Any) -> None:
            L.append(f"| {label} | " + " | ".join(str(fn(T[k])) for k in ("primary", "controller", "energy")) + " |")
        row("published / received", lambda t: f"{t['published']} / {t['count']}")
        row("sequence range", lambda t: f"{t.get('first', '–')}..{t.get('last', '–')}")
        row("missing / duplicate / out-of-order", lambda t: f"{t['missing_count']} / {t['duplicate_count']} / {t['out_of_order']}")
        row("timestamp decreasing / sim_time ≠ seq·dt", lambda t: f"{t['timestamp_decreasing']} / {t['sim_time_mismatch']}")
        row("publish interval mean / median (expected) [ms]",
            lambda t: f"{_f(t['publish_interval_ms']['mean'], 2)} / {_f(t['publish_interval_ms']['median'], 2)} "
                      f"({_f(t['publish_interval_ms']['expected'], 2)})")
        row("latency raw p50 [ms]", lambda t: _f(t["latency_raw"].get("p50_ms")))
        row("latency corrected p50 / p95 / p99 / max [ms]",
            lambda t: " / ".join(_f(t.get("latency_corrected", {}).get(k)) for k in ("p50_ms", "p95_ms", "p99_ms", "max_ms")))
        row("value-rule violations", lambda t: sum(t["value_violations"].values()))
        row("mismatches vs ground truth", lambda t: sum(n for n in t["vs_ground_truth"].values() if isinstance(n, int)))
        nz = T["primary"]["vs_ground_truth"]["noise_reported_minus_true_c"]
        L += ["", f"Reported temperature = round(measured, 3) for every step; reported − true: mean {nz['mean']:+.4f} °C, "
              f"std {nz['std']:.4f} °C (configured noise σ {T['primary']['vs_ground_truth']['noise_std_configured_c']} °C), "
              f"max |·| {nz['max_abs']:.3f} °C. Compressor, defrost, power and energy are identical to ground truth "
              f"(mismatches: {sum(n for k in ('controller', 'energy') for n in T[k]['vs_ground_truth'].values() if isinstance(n, int))}).",
              ""]
        L.append("**Issues:** " + ("none." if not r["issues"] else "; ".join(r["issues"])))
        L.append("")
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dirs", nargs="*", help="run folders (default: every run in the index)")
    ap.add_argument("--index", default=str(DEFAULT_INDEX))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    args = ap.parse_args(argv)
    runs = [load_run(p) for p in args.run_dirs] if args.run_dirs else load_indexed_runs(Path(args.index))
    results = [check_run(r) for r in runs]
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "quality_report.md").write_text(render_markdown(results), encoding="utf-8", newline="\n")
    (out / "quality_summary.json").write_text(json.dumps(results, indent=2, default=float) + "\n", encoding="utf-8", newline="\n")
    for r in results:
        print(f"{r['run_id']:<16} {'PASS' if r['pass'] else 'FAIL'}  " + ("; ".join(r["issues"]) or ""))
    print(f"report: {out / 'quality_report.md'}")
    return 0 if all(r["pass"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
