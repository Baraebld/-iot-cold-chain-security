"""Deliberately faulty detector to TEST isolation (Task 3.1). Disabled in raspberry_pi/config/detection.yaml.

Raises on every `every_n`-th message it sees. Use it to show that a crashing detector raises
detector_health alerts, is disabled after max_errors, and does not affect the other detectors:
    python -m raspberry_pi.tools.replay_detect --jsonl <input> --with-crash-test
"""

from __future__ import annotations

from collections.abc import Iterable

from raspberry_pi.alerts.schema import AlertDraft
from raspberry_pi.detection.base import Detector
from raspberry_pi.mqtt.ingestion import IngestedMessage


class CrashTestDetector(Detector):
    name = "crash_test"
    version = "1"
    message_types = ("primary",)

    def __init__(self, every_n: int = 100) -> None:
        if every_n < 1:
            raise ValueError("every_n must be >= 1")
        super().__init__(every_n=every_n)
        self.every_n = every_n
        self.seen = 0

    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        self.seen += 1
        if self.seen % self.every_n == 0:
            raise RuntimeError(f"deliberate test failure on primary message #{self.seen}")
        return []
