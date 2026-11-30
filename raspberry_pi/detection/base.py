"""Detector interface (Task 3.1).

A detector consumes validated messages (raspberry_pi.mqtt.ingestion.IngestedMessage) one at a time, in
arrival order, keeps its own state, and returns zero or more AlertDraft objects. The DetectionEngine
(engine.py) turns drafts into Alerts and isolates detectors from each other.

Rules for every detector (needed for "offline replay == live"):
  * deterministic: the output depends only on the messages seen so far (payload fields and the Pi
    receive_time carried by the message), never on the wall clock, randomness or I/O;
  * an alert's `timestamp` is the receive_time of the message that triggered it;
  * no blocking calls; state must be bounded (e.g. per run_id, with a cap).
A detector that raises is caught by the engine, counted and reported as a detector_health alert.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from typing import Any, ClassVar

from raspberry_pi.alerts.schema import AlertDraft
from raspberry_pi.mqtt.ingestion import IngestedMessage


class Detector(ABC):
    name: ClassVar[str] = "detector"
    version: ClassVar[str] = "1"
    # message types the engine passes to this detector (None = all, incl. invalid / unknown-topic messages)
    message_types: ClassVar[tuple[str, ...] | None] = None

    def __init__(self, **params: Any) -> None:
        self.params = params

    @abstractmethod
    def process(self, msg: IngestedMessage) -> Iterable[AlertDraft]:
        """Consume one message, update state, return alerts (empty for none)."""

    def describe(self) -> dict[str, Any]:
        return {"name": self.name, "version": self.version, "params": self.params,
                "message_types": list(self.message_types) if self.message_types else None}

    def accepts(self, msg: IngestedMessage) -> bool:
        return self.message_types is None or msg.message_type in self.message_types
