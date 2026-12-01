"""Alert correlation (Task 3.6, optional layer): group raw alerts from several detectors into incidents.

Raw alerts are never changed or dropped; an incident only lists the alert_ids it groups. Rules:
  * heartbeat / info alerts and `detector_health` (the detection system itself) are not incident evidence
  * alerts of the same experiment_id belong to one incident while consecutive alerts are at most `gap_s` apart
    (event time = the alert's `timestamp`, the Pi receive time of the triggering message)
  * an alert without experiment_id (service level) forms incidents of its own key
Incident severity = the highest member severity; `detectors` shows how many independent defenses agree.

    python -m raspberry_pi.alerts.correlate alerts.jsonl [--gap-s 120]    (one alert payload per line)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable
from datetime import datetime
from typing import Any

SEVERITY = ["info", "low", "medium", "high", "critical"]
NOT_EVIDENCE = {"heartbeat", "detector_health"}


def _t(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def is_evidence(a: dict[str, Any]) -> bool:
    return a.get("type") not in NOT_EVIDENCE and a.get("severity") != "info"


def correlate(alerts: Iterable[dict[str, Any]], gap_s: float = 120.0) -> list[dict[str, Any]]:
    """Incidents in order of their first alert. `alerts` are alert payloads (schema alert.schema.json)."""
    if gap_s <= 0:
        raise ValueError("gap_s must be > 0")
    open_: dict[Any, dict[str, Any]] = {}
    done: list[dict[str, Any]] = []
    for a in sorted((a for a in alerts if is_evidence(a)), key=lambda a: (a["timestamp"], a["alert_id"])):
        key = a.get("experiment_id")
        t = _t(a["timestamp"])
        inc = open_.get(key)
        if inc is not None and t - inc["_last"] > gap_s:
            done.append(open_.pop(key))
            inc = None
        if inc is None:
            inc = {"incident_id": f"inc-{len(done) + len(open_) + 1:04d}", "experiment_id": key,
                   "first_time": a["timestamp"], "last_time": a["timestamp"], "first_alert_type": a["type"],
                   "first_detector": a["detector"], "severity": a["severity"], "detectors": [], "types": {},
                   "n_alerts": 0, "alert_ids": [], "_last": t}
            open_[key] = inc
        inc["last_time"], inc["_last"] = a["timestamp"], t
        inc["n_alerts"] += 1
        inc["alert_ids"].append(a["alert_id"])
        inc["types"][a["type"]] = inc["types"].get(a["type"], 0) + 1
        if a["detector"] not in inc["detectors"]:
            inc["detectors"].append(a["detector"])
        if SEVERITY.index(a["severity"]) > SEVERITY.index(inc["severity"]):
            inc["severity"] = a["severity"]
    done += open_.values()
    done.sort(key=lambda i: (i["first_time"], i["incident_id"]))
    for i, inc in enumerate(done, 1):
        inc.pop("_last")
        inc["incident_id"] = f"inc-{i:04d}"
        inc["duration_s"] = round(_t(inc["last_time"]) - _t(inc["first_time"]), 3)
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("alerts_jsonl")
    ap.add_argument("--gap-s", type=float, default=120.0)
    a = ap.parse_args(argv)
    with open(a.alerts_jsonl, encoding="utf-8") as fh:
        alerts = [json.loads(line) for line in fh if line.strip()]
    for inc in correlate(alerts, a.gap_s):
        json.dump(inc, sys.stdout)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
