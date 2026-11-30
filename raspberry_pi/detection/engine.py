"""Detection engine (Task 3.1): runs every detector on every message, isolated from the others.

Isolation:
  * each detector call is wrapped in try/except; an exception (or an invalid return value) is counted
    and reported as a `detector_health` alert (severity high) naming the detector and the error;
  * after `max_errors` errors the detector is disabled (one more detector_health alert, severity critical)
    and the remaining detectors keep running;
  * the engine itself runs in the detect service, a separate process from ingestion, so even a hang or a
    hard crash of detection cannot stop ingestion or the broker.
The engine is used unchanged by the live service and by the offline replay tool (mode "live" / "replay");
everything except alert_id, emitted_time and mode is identical between the two for the same input.
"""

from __future__ import annotations

import logging
import time
import traceback
import uuid
from collections.abc import Callable, Iterable
from typing import Any

from raspberry_pi.alerts.schema import Alert, AlertDraft, experiment_of
from raspberry_pi.alerts.sink import AlertSink
from raspberry_pi.detection.base import Detector
from raspberry_pi.mqtt.ingestion import IngestedMessage
from shared.timeutil import utc_now_iso

log = logging.getLogger("detection")

ENGINE = "engine"  # `detector` field of alerts raised by the engine itself


class _Slot:
    def __init__(self, det: Detector) -> None:
        self.det = det
        self.enabled = True
        self.processed = 0
        self.errors = 0
        self.alerts = 0
        self.busy_s = 0.0
        self.max_call_s = 0.0
        self.last_error: str | None = None


class DetectionEngine:
    def __init__(self, detectors: Iterable[Detector], sink: AlertSink, mode: str = "live", max_errors: int = 5,
                 session_id: str | None = None, clock: Callable[[], str] = utc_now_iso,
                 skip_message_types: tuple[str, ...] = ("alerts",)) -> None:
        if mode not in ("live", "replay"):
            raise ValueError("mode must be live or replay")
        self.slots = [_Slot(d) for d in detectors]
        names = [s.det.name for s in self.slots]
        if len(set(names)) != len(names):
            raise ValueError(f"detector names must be unique: {names}")
        self.sink = sink
        self.mode = mode
        self.max_errors = max(1, max_errors)
        self.session_id = session_id or uuid.uuid4().hex[:10]
        self.clock = clock
        self.skip = skip_message_types
        self.messages = 0
        self.skipped = 0
        self._n = 0
        self._seq: dict[str | None, int] = {}

    # ------------------------------------------------------------------ alerts
    def _emit(self, detector: str, d: AlertDraft) -> Alert:
        self._n += 1
        self._seq[d.run_id] = self._seq.get(d.run_id, 0) + 1
        alert = Alert(alert_id=f"{self.session_id}-{self._n:06d}", type=d.type, severity=d.severity,
                      detector=detector, timestamp=d.timestamp, emitted_time=self.clock(), run_id=d.run_id,
                      experiment_id=experiment_of(d.run_id), sequence=self._seq[d.run_id], reason=d.reason,
                      evidence=d.evidence, triggering_messages=tuple(d.triggering_messages)[:50],
                      sim_time_s=d.sim_time_s, mode=self.mode)
        self.sink.emit(alert)
        return alert

    def health(self, reason: str, evidence: dict[str, Any], severity: str = "high", msg: IngestedMessage | None = None,
               type_: str = "detector_health") -> Alert:
        """Alert about the detection system itself (crashed / disabled detector, unclean service restart)."""
        return self._emit(ENGINE, AlertDraft(
            type=type_, severity=severity, reason=reason, run_id=msg.run_id if msg else None,
            timestamp=msg.receive_time if msg else self.clock(), evidence=evidence,
            triggering_messages=(msg.ref(),) if msg else (), sim_time_s=msg.sim_time_s if msg else None))

    # ------------------------------------------------------------------ messages
    def process(self, msg: IngestedMessage) -> list[Alert]:
        """Run every enabled detector on one message. Never raises."""
        out: list[Alert] = []
        if msg.message_type in self.skip:  # our own alerts coming back from the broker
            self.skipped += 1
            return out
        self.messages += 1
        for s in self.slots:
            if not s.enabled or not s.det.accepts(msg):
                continue
            t0 = time.perf_counter()
            try:
                drafts = list(s.det.process(msg) or [])
                if not all(isinstance(d, AlertDraft) for d in drafts):
                    raise TypeError(f"process() must return AlertDraft objects, got "
                                    f"{sorted({type(d).__name__ for d in drafts})}")
            except Exception as exc:  # noqa: BLE001 - isolation: a detector bug must not stop the others
                s.errors += 1
                s.last_error = f"{type(exc).__name__}: {exc}"
                disable = s.errors >= self.max_errors
                if disable:
                    s.enabled = False
                log.error("detector %s failed (%d/%d)%s: %s", s.det.name, s.errors, self.max_errors,
                          "; DISABLED" if disable else "", s.last_error, extra={"run_id": msg.run_id})
                tb = traceback.extract_tb(exc.__traceback__)
                out.append(self.health(
                    f"detector {s.det.name} raised {s.last_error}"
                    + (f"; disabled after {s.errors} errors" if disable else f" (error {s.errors} of {self.max_errors} "
                                                                             "before it is disabled)"),
                    {"detector": s.det.name, "error_type": type(exc).__name__, "error": str(exc)[:300],
                     "where": f"{tb[-1].name}:{tb[-1].lineno}" if tb else None, "errors_total": s.errors,
                     "max_errors": self.max_errors, "disabled": disable},
                    severity="critical" if disable else "high", msg=msg))
                continue
            finally:
                dt = time.perf_counter() - t0
                s.busy_s += dt
                s.max_call_s = max(s.max_call_s, dt)
                s.processed += 1
            for d in drafts:
                out.append(self._emit(s.det.name, d))
                s.alerts += 1
        return out

    def stats(self) -> dict[str, Any]:
        return {"mode": self.mode, "session_id": self.session_id, "messages": self.messages,
                "skipped_own_alerts": self.skipped, "alerts": self._n,
                "detectors": {s.det.name: {"enabled": s.enabled, "processed": s.processed, "errors": s.errors,
                                           "alerts": s.alerts, "busy_s": round(s.busy_s, 4),
                                           "max_call_ms": round(s.max_call_s * 1000, 3), "last_error": s.last_error}
                              for s in self.slots}}
