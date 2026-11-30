"""Verify an attack experiment after it ran (Task 2.2): measured effect + Pi DB contents.

1. Effect on the primary temperature (SIMULATED ground truth vs what was sent), over the attack window:
   |reported - true| for every attacker-produced primary value (inject: the fake messages;
   substitute: the rewritten messages), the true and spoofed ranges, and the minutes the true
   temperature exceeded the cold-chain limit (8 °C) while every primary value sent for that step
   stayed at or below it ("hidden excursion").
2. Pi DB: exports the run (run_id + receive window, Pi clock corrected by the measured offset)
   into <run_dir>/received/ and matches it MESSAGE BY MESSAGE against sent_messages.jsonl. The
   comparison covers all payload fields, including timestamp and sequence. Result: matched / missing
   (sent, not in the DB) / extra (in the DB, not sent), per source.
3. Writes <run_dir>/attack_verification.json and fills metadata.json -> observed_effect.

    python -m pc.attacks.verify_attack datasets/attacks/spoof-offset-sub
    python -m pc.attacks.verify_attack datasets/attacks/spoof-offset-sub --no-pi     # effect only
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from pc.tools.export_from_pi import FILES, pull_window
from shared.timeutil import parse_iso_z, to_iso_z, utc_now_iso

COLD_CHAIN_LIMIT_C = 8.0     # upper limit of the usual 2-8 °C chilled cold chain
NUMERIC = {"sequence", "sim_time_s", "temperature_c", "compressor_reported", "defrost_reported", "power_w",
           "energy_wh_cumulative"}
SKIP_COLUMNS = {"id", "receive_time", "topic"}
ATTACK_SOURCES = ("attacker_inject", "attacker_substitute")


def load_sent(run_dir: Path) -> list[dict[str, Any]]:
    with (run_dir / "sent_messages.jsonl").open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def load_labels(run_dir: Path) -> list[dict[str, str]]:
    with (run_dir / "labels.csv").open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _stats(x: np.ndarray) -> dict[str, float]:
    if x.size == 0:
        return {"n": 0}
    return {"n": int(x.size), "mean": float(x.mean()), "median": float(np.median(x)), "p95": float(np.percentile(x, 95)),
            "min": float(x.min()), "max": float(x.max())}


def effect(run_dir: Path) -> dict[str, Any]:
    gt = pd.read_csv(run_dir / "ground_truth.csv").set_index("step")
    dt = float(gt["sim_time_s"].diff().median())
    sent = load_sent(run_dir)
    lab = next(r for r in load_labels(run_dir) if r["label"] == "attack")
    first, last = int(lab["first_attacked_step"]), int(lab["last_attacked_step"])
    prim = [r for r in sent if r["topic_name"] == "primary" and r["published"]]
    spoof = [r for r in prim if r["source"] in ATTACK_SOURCES]
    legit_out = [r for r in prim if r["source"] == "simulator" and not r["attack_active"]]
    legit_in = [r for r in prim if r["source"] == "simulator" and r["attack_active"]]

    def err(recs: list[dict[str, Any]]) -> np.ndarray:
        return np.array([abs(r["payload"]["temperature_c"] - gt.at[r["step"], "true_temperature_c"]) for r in recs])

    true_win = gt.loc[first:last, "true_temperature_c"]
    sent_by_step: dict[int, list[float]] = {}
    for r in prim:
        sent_by_step.setdefault(r["step"], []).append(r["payload"]["temperature_c"])
    hot = gt["true_temperature_c"] > COLD_CHAIN_LIMIT_C
    hidden = [k for k in true_win.index if hot[k] and all(v <= COLD_CHAIN_LIMIT_C for v in sent_by_step.get(k, []))]
    shown = [k for k in true_win.index if hot[k] and k not in hidden]
    spoof_vals = np.array([r["payload"]["temperature_c"] for r in spoof])
    seqs = [r["payload"]["sequence"] for r in spoof]
    legit_seq_in = [r["payload"]["sequence"] for r in legit_in]
    seq_info: dict[str, Any] = {"spoof_first": seqs[0] if seqs else None, "spoof_last": seqs[-1] if seqs else None}
    if legit_in:
        seq_info["legit_first_in_window"] = legit_seq_in[0]
        seq_info["spoof_equal_to_legit_same_step"] = sum(
            1 for r in spoof for q in legit_in if q["step"] == r["step"] and q["payload"]["sequence"] == r["payload"]["sequence"])
    return {
        "window_steps": [first, last], "window_sim_s": [float(lab["start_sim_s"]), float(lab["end_sim_s"])],
        "mode": lab["mode"],
        "spoofed_messages_sent": len(spoof),
        "legit_primary_messages_in_window": len(legit_in),
        "abs_reported_minus_true_c": _stats(err(spoof)),
        "abs_legit_minus_true_outside_window_c": _stats(err(legit_out)),
        "true_temperature_in_window_c": {"min": float(true_win.min()), "max": float(true_win.max())},
        "spoofed_values_c": {"min": float(spoof_vals.min()), "max": float(spoof_vals.max())} if spoof else {},
        "minutes_true_above_limit_in_window": len(hidden + shown) * dt / 60,
        "minutes_true_above_limit_hidden_on_primary": len(hidden) * dt / 60,
        "cold_chain_limit_c": COLD_CHAIN_LIMIT_C,
        "sequence": seq_info,
        "devices_in_spoofed_messages": sorted({r["payload"]["device_id"] for r in spoof}),
        "scenario_faults": [r for r in load_labels(run_dir) if r["label"] == "scenario_fault"],
    }


def _norm(field: str, v: Any) -> Any:
    if v is None or v == "":
        return None
    return float(v) if field in NUMERIC else v


def _key(topic: str, payload: dict[str, Any]) -> tuple[Any, ...]:
    return (topic, tuple(sorted((k, _norm(k, v)) for k, v in payload.items())))


def pi_match(run_dir: Path, host: str = "coldpi", wait_s: float = 60) -> dict[str, Any]:
    meta = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    run_id = meta["run_id"]
    off = ((meta.get("clock_offset") or {}).get("before") or {}).get("offset_pi_minus_pc_s", 0.0)
    shift = timedelta(seconds=off)
    since = to_iso_z(parse_iso_z(meta["started_utc"]) + shift - timedelta(seconds=5))
    until = to_iso_z(parse_iso_z(meta["finished_utc"]) + shift + timedelta(seconds=30))
    published = [r for r in load_sent(run_dir) if r["published"]]
    rx_dir = run_dir / "received"
    # Messages can carry another run_id than the experiment's (a replay re-sends old payloads verbatim):
    # export every run_id that was published, same receive window. Own run_id -> received/, others ->
    # received/foreign/<run_id>/.
    per_run_id = Counter(r["payload"]["run_id"] for r in published)
    per_run_id.setdefault(run_id, 0)
    dirs: dict[str, Path] = {}
    exports: dict[str, Any] = {}
    for rid, n in per_run_id.items():
        d = rx_dir if rid == run_id else rx_dir / "foreign" / rid
        own = rid == run_id
        res = pull_window(rid, since, until, d, host,
                          lambda r, n=n, own=own: sum(v for k, v in r["counts"].items()
                                                      if own or k != "invalid_messages") >= n, wait_s)
        dirs[rid] = d
        exports[rid] = {k: res[k] for k in ("counts", "exported_utc_pc")}
    res = match_received(run_dir)
    return {"run_id": run_id, "since_pi": since, "until_pi": until, "clock_offset_used_s": off, **res,
            "export": exports}


def match_received(run_dir: Path) -> dict[str, Any]:
    """Compare every published message (sent_messages.jsonl) with the Pi DB rows exported to received/
    (own run_id) and received/foreign/<run_id>/ (other run_ids, e.g. replayed payloads). Offline: it uses
    the export saved by pi_match, so the check can be repeated without the Pi (Task 2.5)."""
    run_id = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))["run_id"]
    published = [r for r in load_sent(run_dir) if r["published"]]
    rx_dir = run_dir / "received"
    per_run_id = Counter(r["payload"]["run_id"] for r in published)
    per_run_id.setdefault(run_id, 0)
    dirs = {rid: rx_dir if rid == run_id else rx_dir / "foreign" / rid for rid in per_run_id}
    sent_keys: Counter[tuple[Any, ...]] = Counter()
    source_of: dict[tuple[Any, ...], str] = {}
    for r in published:
        k = _key(r["topic"], r["payload"])
        sent_keys[k] += 1
        source_of[k] = r["source"]
    pi_keys: Counter[tuple[Any, ...]] = Counter()
    for d in dirs.values():
        for f in FILES[:-1]:
            with (d / f).open(encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh):
                    pi_keys[_key(row["topic"], {k: v for k, v in row.items() if k not in SKIP_COLUMNS})] += 1
    invalid_rows = 0
    with (rx_dir / FILES[-1]).open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            invalid_rows += 1
            try:
                obj = json.loads(row["payload_text"] or "")
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                k = _key(row["topic"], obj)
                if k in sent_keys:
                    pi_keys[k] += 1
    matched, missing, extra = sent_keys & pi_keys, sent_keys - pi_keys, pi_keys - sent_keys
    per_source: dict[str, dict[str, int]] = {}
    for k, n in sent_keys.items():
        d = per_source.setdefault(source_of[k], {"sent": 0, "in_pi_db": 0})
        d["sent"] += n
        d["in_pi_db"] += matched.get(k, 0)
    return {"sent_published": sum(sent_keys.values()), "pi_rows": sum(pi_keys.values()),
            "matched": sum(matched.values()), "missing": sum(missing.values()), "extra": sum(extra.values()),
            "invalid_rows_in_window": invalid_rows, "per_source": per_source,
            "run_ids_published": dict(per_run_id), "match": not missing and not extra}


def summarize(e: dict[str, Any], pi: dict[str, Any] | None) -> str:
    a = e["abs_reported_minus_true_c"]
    if not e["spoofed_messages_sent"]:  # the attack does not touch the primary temperature
        s = (f"primary temperature not attacked ({e['mode']}); true {e['true_temperature_in_window_c']['min']:.2f}.."
             f"{e['true_temperature_in_window_c']['max']:.2f} C in the window")
        if e["minutes_true_above_limit_in_window"]:
            s += (f"; true > {e['cold_chain_limit_c']:g} C for {e['minutes_true_above_limit_in_window']:.0f} min "
                  f"in the window, {e['minutes_true_above_limit_hidden_on_primary']:.0f} min of it hidden on primary")
        if pi is not None:
            s += (f"; Pi DB {pi['matched']}/{pi['sent_published']} messages matched, {pi['missing']} missing, "
                  f"{pi['extra']} extra")
        return s
    s = (f"{e['spoofed_messages_sent']} attacker-produced primary messages ({e['mode']}); |reported - true| mean "
         f"{a.get('mean', float('nan')):.3f} K, max {a.get('max', float('nan')):.3f} K; true {e['true_temperature_in_window_c']['min']:.2f}"
         f"..{e['true_temperature_in_window_c']['max']:.2f} C vs spoofed {e['spoofed_values_c'].get('min', float('nan')):.2f}.."
         f"{e['spoofed_values_c'].get('max', float('nan')):.2f} C")
    if e["minutes_true_above_limit_in_window"]:
        s += (f"; true > {e['cold_chain_limit_c']:g} C for {e['minutes_true_above_limit_in_window']:.0f} min, "
              f"{e['minutes_true_above_limit_hidden_on_primary']:.0f} min of it hidden on primary")
    if pi is not None:
        s += f"; Pi DB {pi['matched']}/{pi['sent_published']} messages matched, {pi['missing']} missing, {pi['extra']} extra"
    return s


Extra = Callable[[Path, dict[str, Any] | None, str], dict[str, Any]]


def verify(run_dir: Path, host: str = "coldpi", with_pi: bool = True, extra: Extra | None = None) -> dict[str, Any]:
    """extra(run_dir, pi_db_result, host) -> attack-specific analysis; stored under "attack_specific" and its
    "summary" appended to the summary line."""
    e = effect(run_dir)
    pi = pi_match(run_dir, host) if with_pi else None
    out = {"verified_utc": utc_now_iso(), "data_origin": "simulated", "effect": e, "pi_db": pi,
           "summary": summarize(e, pi)}
    if extra is not None:
        out["attack_specific"] = extra(run_dir, pi, host)
        out["summary"] += "; " + out["attack_specific"]["summary"]
    (run_dir / "attack_verification.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    meta_path = run_dir / "metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["observed_effect"] = {"status": "measured", "verified_utc": out["verified_utc"], "summary": out["summary"],
                               "pi_db_match": None if pi is None else pi["match"],
                               "details": "attack_verification.json"}
    meta_path.write_text(json.dumps(meta, indent=2, default=str) + "\n", encoding="utf-8", newline="\n")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir")
    ap.add_argument("--pi-host", default="coldpi")
    ap.add_argument("--no-pi", action="store_true", help="skip the Pi DB check")
    args = ap.parse_args(argv)
    out = verify(Path(args.run_dir), args.pi_host, not args.no_pi)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(out["summary"])
    if out["pi_db"]:
        print("per source:", out["pi_db"]["per_source"])
    return 0 if out["pi_db"] is None or out["pi_db"]["match"] else 1


if __name__ == "__main__":
    sys.exit(main())
