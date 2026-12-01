"""Characterise normal agreement between the SIMULATED primary (reference-coupled mode) and the PHYSICAL
ESP8266/DHT11 reference, and propose the Defense-1 tolerance (Task 3.2, step 5).

Data = what the Pi received (its DB, Pi receive_time clock), because that is what the Pi detector will compare:
  <run_dir>/received_primary_temperature.csv    (pc.tools.export_from_pi, run_id + time window)
  <run_dir>/received_reference_temperature.csv  (raspberry_pi.tools.export_reference, same time window)

Pairing (the same rule Task 3.3 will use): for each received primary message, the latest reference with
sensor_status "ok" received at most max_ref_age_s (30 s) earlier; otherwise the primary message is skipped.
Two views: raw (primary vs latest DHT11 value) and smoothed (60 s rolling median on both sides, by receive time).

Tolerance (smoothed difference), rounded UP to 0.5 C:
    tol = DHT11 accuracy (2.0 C)  +  max(DHT11 half-resolution 0.5 C, observed p99 |smoothed difference|)
In the coupled lab setup the primary is derived from the DHT11 itself, so the DHT11's ABSOLUTE error cancels and the
observed spread contains only resolution, smoothing lag and model noise. The accuracy term is added because in a real
deployment the primary is an independent sensor and the DHT11 may be off by up to +-2 C.

    python -m pc.analysis.reference_agreement datasets/reference/coupled-001            # export from Pi + analyse
    python -m pc.analysis.reference_agreement datasets/reference/coupled-001 --no-export
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from shared.config_loader import REPO_ROOT
from shared.timeutil import parse_iso_z, to_iso_z, utc_now_iso

DHT11_ACCURACY_C = 2.0
DHT11_RESOLUTION_C = 1.0
DEFAULT_OUT = REPO_ROOT / "datasets" / "processed" / "reference_agreement.json"
REF_FILE = "received_reference_temperature.csv"
PRIMARY_FILE = "received_primary_temperature.csv"


def _t(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True, format="ISO8601")


def _q(x: pd.Series | np.ndarray, qs: tuple[float, ...] = (0.01, 0.05, 0.5, 0.95, 0.99)) -> dict[str, float | None]:
    a = np.asarray(x, dtype=float)
    a = a[~np.isnan(a)]
    if a.size == 0:
        return {"n": 0}
    out: dict[str, Any] = {"n": int(a.size), "mean": round(float(a.mean()), 4), "std": round(float(a.std()), 4),
                           "min": round(float(a.min()), 4), "max": round(float(a.max()), 4)}
    for q in qs:
        out[f"p{int(q * 100)}"] = round(float(np.quantile(a, q)), 4)
    return out


def round_up(x: float, step: float = 0.5) -> float:
    return math.ceil(x / step - 1e-9) * step


def characterize(primary: pd.DataFrame, reference: pd.DataFrame, window_s: float = 60.0,
                 max_ref_age_s: float = 30.0) -> tuple[dict[str, Any], pd.DataFrame]:
    """Agreement statistics + per-primary-message pairs. Inputs: Pi-received rows (receive_time ISO Z)."""
    p = primary[["receive_time", "temperature_c"]].copy()
    p["rt"] = _t(p["receive_time"])
    p = p.sort_values("rt").reset_index(drop=True)
    r = reference.copy()
    r["rt"] = _t(r["receive_time"])
    r = r.sort_values("rt").reset_index(drop=True)
    ok = r[r["sensor_status"] == "ok"][["rt", "temperature_c"]].rename(columns={"temperature_c": "ref_c"})
    win = f"{int(window_s)}s"
    p["primary_smoothed_c"] = p.set_index("rt")["temperature_c"].rolling(win).median().to_numpy()
    ok = ok.copy()
    ok["ref_smoothed_c"] = ok.set_index("rt")["ref_c"].rolling(win).median().to_numpy()
    ok["ref_rt"] = ok["rt"]
    pairs = pd.merge_asof(p, ok, on="rt", direction="backward")
    pairs["ref_age_s"] = (pairs["rt"] - pairs["ref_rt"]).dt.total_seconds()
    fresh = pairs["ref_age_s"].notna() & (pairs["ref_age_s"] <= max_ref_age_s)
    pairs["paired"] = fresh
    pairs["diff_raw_c"] = np.where(fresh, pairs["temperature_c"] - pairs["ref_c"], np.nan)
    pairs["diff_smoothed_c"] = np.where(fresh, pairs["primary_smoothed_c"] - pairs["ref_smoothed_c"], np.nan)
    # skip the first window (rolling medians still filling)
    warm = pairs["rt"] >= pairs["rt"].iloc[0] + pd.Timedelta(seconds=window_s) if len(pairs) else pairs["paired"]
    d_raw = pairs.loc[fresh & warm, "diff_raw_c"]
    d_s = pairs.loc[fresh & warm, "diff_smoothed_c"]

    p99_abs = float(np.quantile(np.abs(d_s), 0.99)) if len(d_s) else float("nan")
    observed = max(DHT11_RESOLUTION_C / 2, p99_abs) if not math.isnan(p99_abs) else float("nan")
    tol = round_up(DHT11_ACCURACY_C + observed) if not math.isnan(observed) else None

    # stream statistics only over the run itself: the export has a 2 min margin on both sides for the smoother,
    # which can contain unrelated messages (e.g. an earlier reboot test)
    if len(p):
        r = r[(r["rt"] >= p["rt"].iloc[0]) & (r["rt"] <= p["rt"].iloc[-1])]
    intervals = r["rt"].diff().dt.total_seconds()
    synced = r[r["time_synced"].astype(str).isin(["1", "True", "true"]) & r["timestamp"].notna()]
    transport = (synced["rt"] - _t(synced["timestamp"])).dt.total_seconds() if len(synced) else pd.Series([], dtype=float)
    seq_gaps = 0
    for _, g in r.groupby("boot_id"):
        s = g.sort_values("rt")["sequence"].astype(int)
        seq_gaps += int((s.diff().dropna() - 1).clip(lower=0).sum())

    stats: dict[str, Any] = {
        "pairing": {"rule": f"latest reference with sensor_status ok received <= {max_ref_age_s:g} s before the "
                            "primary message (Pi receive_time)",
                    "primary_messages": int(len(p)), "paired": int(fresh.sum()),
                    "skipped_no_fresh_reference": int((~fresh).sum()),
                    "warmup_excluded_s": window_s},
        "difference_raw_c": _q(d_raw),
        "abs_difference_raw_c": _q(np.abs(d_raw)),
        "difference_smoothed_c": _q(d_s),
        "abs_difference_smoothed_c": _q(np.abs(d_s)),
        "reference_age_at_primary_s": _q(pairs.loc[fresh, "ref_age_s"]),
        "reference_stream": {
            "messages": int(len(r)), "status_counts": {k: int(v) for k, v in r["sensor_status"].value_counts().items()},
            "boot_ids": sorted(r["boot_id"].astype(str).unique().tolist()), "sequence_gaps": seq_gaps,
            "interval_s": _q(intervals),
            "time_synced_messages": int(len(synced)),
            "receive_minus_esp_timestamp_s": _q(transport),
            "temperature_ok_c": _q(r.loc[r["sensor_status"] == "ok", "temperature_c"]),
            "humidity_ok_pct": _q(r.loc[r["sensor_status"] == "ok", "humidity_pct"]),
        },
        "tolerance": None if tol is None else {
            "tolerance_c": tol,
            "applies_to": f"|primary_smoothed - reference_smoothed|, {int(window_s)} s rolling medians",
            "formula": "round_up_0.5( DHT11 accuracy 2.0 + max(DHT11 half-resolution 0.5, observed p99 |smoothed diff|) )",
            "dht11_accuracy_c": DHT11_ACCURACY_C, "dht11_half_resolution_c": DHT11_RESOLUTION_C / 2,
            "observed_p99_abs_smoothed_diff_c": round(p99_abs, 3),
            "justification": ("In the coupled lab setup the primary is derived from the DHT11, so the DHT11's absolute "
                              "error cancels and the observed spread is resolution + smoothing lag + simulated noise. "
                              "The +-2 C DHT11 accuracy is added for the real case of an independent primary sensor. "
                              "Rounded up to 0.5 C."),
        },
        "spoof_offset_detectability": None if tol is None else {
            "never_detected_below_c": round(max(0.0, tol - p99_abs), 2),
            "min_reliably_detected_offset_c": round(tol + p99_abs, 2),
            "real_independent_sensor_worst_case_c": round(tol + p99_abs + DHT11_ACCURACY_C, 2),
            "note": ("A sustained offset d shifts the smoothed difference by d. In this lab setup |d| > tol + p99 is "
                     "always above the tolerance and |d| < tol - p99 never is. With an independent primary the DHT11's "
                     "own +-2 C error can mask part of d, so the worst case is tol + p99 + 2 C."),
        },
    }
    return stats, pairs


def export(run_dir: Path, host: str = "coldpi") -> dict[str, Any]:
    from pc.tools.export_from_pi import export_run, ssh

    res = export_run(run_dir, host)
    meta = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    since = to_iso_z(parse_iso_z(meta["started_utc"]) - timedelta(minutes=2))
    until = to_iso_z(parse_iso_z(meta.get("finished_utc") or utc_now_iso()) + timedelta(minutes=2))
    remote = f"coldchain/data/exports/{meta['run_id']}/{REF_FILE}"
    print(ssh(host, f"cd ~/coldchain/app && ~/coldchain/venv/bin/python -m raspberry_pi.tools.export_reference "
                    f"--since {since} --until {until} --out ~/{remote}").strip())
    subprocess.run(["scp", "-q", "-B", f"{host}:{remote}", str(run_dir)], check=True, timeout=600)
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dirs", nargs="+", type=Path, help="reference-coupled run folder(s)")
    ap.add_argument("--no-export", action="store_true", help="use the CSVs already in the run folder(s)")
    ap.add_argument("--window-s", type=float, default=60.0)
    ap.add_argument("--max-ref-age-s", type=float, default=30.0)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)

    prim, refs, runs = [], [], []
    for rd in args.run_dirs:
        if not args.no_export:
            export(rd)
        meta = json.loads((rd / "run_metadata.json").read_text(encoding="utf-8"))
        if meta.get("mode") != "reference-coupled":
            print(f"{rd}: not a reference-coupled run", file=sys.stderr)
            return 2
        prim.append(pd.read_csv(rd / PRIMARY_FILE))
        refs.append(pd.read_csv(rd / REF_FILE))
        runs.append({"run_id": meta["run_id"], "started_utc": meta["started_utc"],
                     "finished_utc": meta.get("finished_utc"), "duration_sim_s": meta["duration_sim_s"],
                     "seed": meta["seed"], "reference_coupling": meta.get("reference_coupling"),
                     "physical_setup": meta.get("physical_setup")})
    stats, pairs = characterize(pd.concat(prim), pd.concat(refs).drop_duplicates(), args.window_s,
                                args.max_ref_age_s)
    for rd in args.run_dirs:
        pairs.drop(columns=["rt", "ref_rt"]).to_csv(rd / "agreement_pairs.csv", index=False, lineterminator="\n")
    out = {"generated_utc": utc_now_iso(), "task": "3.2 reference agreement characterisation",
           "data_origin": {"primary": "SIMULATED (reference-coupled mode)",
                           "reference": "PHYSICAL ESP8266 NodeMCU + DHT11 measurement"},
           "runs": runs, "window_s": args.window_s, "max_ref_age_s": args.max_ref_age_s, **stats}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    tol = stats["tolerance"]
    print(json.dumps({k: stats[k] for k in ("pairing", "abs_difference_smoothed_c", "reference_age_at_primary_s")},
                     indent=1))
    print(f"proposed tolerance: {tol and tol['tolerance_c']} C; detectability: {stats['spoof_offset_detectability']}")
    print(f"-> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
