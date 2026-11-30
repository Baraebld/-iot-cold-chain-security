"""Heartbeat detector (Task 3.1): the only "detector" of the framework task. It detects nothing.

It proves the path ingestion -> detection -> alert (MQTT + DB + JSONL) end to end. For every run_id:
  * at the first valid primary message: alert `heartbeat` "run first seen";
  * then every `interval_sim_s` of SIMULATED time (sim_time_s of the primary messages): alert `heartbeat`
    with the number of messages per type and of invalid messages seen for that run since the last one.
Severity info. Simulated time (not wall time) keeps it deterministic, so replay == live.
"""

from __future__ import annotations

from collections import Counter, OrderedDict
from collections.abc import Iterable
from typing import Any

from raspberry_pi.alerts.schema import AlertDraft
from raspberry_pi.detection.base import Detector
from raspberry_pi.mqtt.ingestion import IngestedMessage

MAX_RUNS = 1000  # bounded state: least recently seen run_ids are forgotten


class _Run:
    def __init__(self, first_sim: float) -> None:
        self.next_due = first_sim
        self.counts: Counter[str] = Counter()
        self.total: Counter[str] = Counter()
        self.beats = 0


class HeartbeatDetector(Detector):
    name = "heartbeat"
    version = "1"
    message_types = None  # counts every message (also invalid ones), beats on primary

    def __init__(self, interval_sim_s: float = 3600.0) -> None:
        if interval_sim_s <= 0:
            raise ValueError("interval_sim_s must be > 0")
        super().__init__(interval_sim_s=interval_sim_s)
        self.interval = float(interval_sim_s)
        self.runs: OrderedDict[str, _Run] = OrderedDict()

    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        rid = msg.run_id
        if rid is None:
            return []
        key = (msg.message_type or "unknown") if msg.valid else "invalid"
        run = self.runs.get(rid)
        if run is not None:
            run.counts[key] += 1
            run.total[key] += 1
            self.runs.move_to_end(rid)
        t = msg.sim_time_s
        if not (msg.valid and msg.message_type == "primary" and t is not None):
            return []
        first = run is None
        if first:
            run = self.runs[rid] = _Run(t)
            run.counts[key] += 1
            run.total[key] += 1
            if len(self.runs) > MAX_RUNS:
                self.runs.popitem(last=False)
        if t < run.next_due:
            return []
        while run.next_due <= t:
            run.next_due += self.interval
        run.beats += 1
        ev: dict[str, Any] = {"beat": run.beats, "sim_time_s": t, "interval_sim_s": self.interval,
                              "messages_since_last": dict(sorted(run.counts.items())),
                              "messages_total": dict(sorted(run.total.items()))}
        run.counts.clear()
        reason = (f"heartbeat: run {rid} first seen at sim {t:.0f} s" if first else
                  f"heartbeat #{run.beats} for run {rid} at sim {t / 3600:.2f} h: "
                  f"{sum(ev['messages_since_last'].values())} messages since the last heartbeat")
        return [AlertDraft(type="heartbeat", severity="info", reason=reason, run_id=rid, timestamp=msg.receive_time,
                           evidence=ev, triggering_messages=(msg.ref(),), sim_time_s=t)]
