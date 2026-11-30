"""Where alerts go (Task 3.1).

LiveAlertSink: every alert is
  1. appended to <data>/alerts/alerts_YYYYMMDD.jsonl (first, so nothing is lost),
  2. inserted into the SQLite `alerts` table (unique alert_id; payload_json keeps the full alert),
  3. published as JSON to lab/fridge01/security/alerts (QoS 1).
Each step is independent: a failing broker or DB never loses the alert from the other outputs.
The ingest service also receives the published alert and stores it with INSERT OR IGNORE, so the alerts
table holds it once.

MemoryAlertSink: collects alerts in a list (offline replay, tests).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from raspberry_pi.alerts.schema import Alert, validate_payload
from raspberry_pi.mqtt.ingestion import DailyJsonlWriter
from raspberry_pi.mqtt.storage import MessageStore
from shared.timeutil import utc_now

log = logging.getLogger("alerts")


class AlertSink(Protocol):
    def emit(self, alert: Alert) -> None: ...


class MemoryAlertSink:
    def __init__(self) -> None:
        self.alerts: list[Alert] = []

    def emit(self, alert: Alert) -> None:
        self.alerts.append(alert)


class LiveAlertSink:
    def __init__(self, topic: str, publish: Callable[[str, str], None] | None, store: MessageStore | None,
                 jsonl_dir: Path | None) -> None:
        self.topic = topic
        self.publish = publish
        self.store = store
        self.writer = DailyJsonlWriter(jsonl_dir, prefix="alerts") if jsonl_dir else None
        self.counts = {"emitted": 0, "invalid": 0, "jsonl_errors": 0, "db_errors": 0, "publish_errors": 0}

    def emit(self, alert: Alert) -> None:
        payload = alert.to_payload()
        self.counts["emitted"] += 1
        errors = validate_payload(payload)
        if errors:  # a detector bug; still record the alert locally, but flag it
            self.counts["invalid"] += 1
            log.error("alert %s does not match alert.schema.json: %s", alert.alert_id, errors[:3],
                      extra={"run_id": alert.run_id})
        if self.writer is not None:
            try:
                self.writer.write(payload, utc_now())
            except Exception:  # noqa: BLE001
                self.counts["jsonl_errors"] += 1
                log.exception("alert JSONL write failed")
        if self.store is not None:
            try:
                self.store.insert_valid("alerts", self.topic, alert.emitted_time, payload)
            except Exception:  # noqa: BLE001
                self.counts["db_errors"] += 1
                log.exception("alert DB insert failed")
        if self.publish is not None and not errors:
            try:
                self.publish(self.topic, alert.to_json())
            except Exception:  # noqa: BLE001
                self.counts["publish_errors"] += 1
                log.exception("alert publish failed")
        lvl = logging.INFO if alert.severity in ("info", "low") else logging.WARNING
        log.log(lvl, "alert %s %s/%s: %s", alert.severity, alert.detector, alert.type, alert.reason,
                extra={"run_id": alert.run_id, "alert_id": alert.alert_id, "alert_sequence": alert.sequence})

    def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
