"""Validated MQTT ingestion pipeline, shared by the Pi services (Task 1.2, refactored in Task 3.1).

For EVERY message the MQTT network thread calls `Ingestion.handle()`, which
  1. records receive_time (UTC, Pi clock)
  2. appends the message to a raw JSONL log (always, before any validation, so nothing is lost)
  3. validates it (shared/message_schemas.py: topic, UTF-8, strict JSON, JSON Schema, timestamp, device_id)
  4. puts an `IngestedMessage` on an internal queue (non-blocking; a full queue drops and counts)

A `QueueWorker` thread takes messages off the queue and gives each one to a sink:
  * the ingest service (raspberry_pi.mqtt.subscriber): StorageSink -> SQLite
  * the detect service (raspberry_pi.detection.service): the detection engine
The sink runs outside the MQTT network thread, so slow storage or detection never stalls the MQTT
keepalive. Neither handle() nor the worker ever raises: errors are logged and counted.
"""

from __future__ import annotations

import base64
import json
import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from raspberry_pi.mqtt.storage import MessageStore
from shared.config_loader import AppConfig, MqttCredentials
from shared.message_schemas import MessageValidator, ValidationResult
from shared.timeutil import to_iso_z, utc_now

log = logging.getLogger("ingestion")

MAX_RAW_CHARS = 4096  # cap stored raw text of undecodable/unparseable payloads in JSONL
QUEUE_MAX = 100_000   # ~ 9 sim-days of all three topics at speedup 1000; a full queue drops, never blocks MQTT


@dataclass(frozen=True)
class IngestedMessage:
    """One received MQTT message after validation: the unit that sinks and detectors consume."""

    topic: str
    receive_time: str                  # UTC ISO-8601 Z, Pi clock
    valid: bool
    message_type: str | None           # primary / controller / energy / reference / alerts, None = unknown topic
    payload: dict[str, Any] | None     # parsed JSON object (also for some invalid messages), else None
    reason: str | None = None          # validation failure reason
    payload_bytes: int = 0
    raw: bytes = field(default=b"", repr=False, compare=False)  # original bytes (for invalid-message storage)
    arrival: int = field(default=0, compare=False)  # arrival order in this process (1, 2, ...), 0 = unknown

    @property
    def run_id(self) -> str | None:
        v = (self.payload or {}).get("run_id")
        return v if isinstance(v, str) else None

    @property
    def sequence(self) -> int | None:
        v = (self.payload or {}).get("sequence")
        return v if isinstance(v, int) and not isinstance(v, bool) else None

    @property
    def sim_time_s(self) -> float | None:
        v = (self.payload or {}).get("sim_time_s")
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    def ref(self) -> dict[str, Any]:
        """Reference used in alerts (triggering_messages)."""
        return {"topic": self.topic, "sequence": self.sequence if self.sequence is not None else 0,
                "receive_time": self.receive_time, "run_id": self.run_id}

    def to_record(self) -> dict[str, Any]:
        """JSON-serialisable form (detect input log, replay tool)."""
        rec: dict[str, Any] = {"receive_time": self.receive_time, "topic": self.topic, "valid": self.valid,
                               "message_type": self.message_type, "payload_bytes": self.payload_bytes}
        if self.payload is not None:
            rec["payload"] = self.payload
        if self.reason:
            rec["invalid_reason"] = self.reason
        return rec

    @classmethod
    def from_record(cls, rec: dict[str, Any]) -> IngestedMessage:
        payload = rec.get("payload")
        return cls(topic=rec["topic"], receive_time=rec["receive_time"], valid=bool(rec.get("valid")),
                   message_type=rec.get("message_type"), payload=payload if isinstance(payload, dict) else None,
                   reason=rec.get("invalid_reason"), payload_bytes=int(rec.get("payload_bytes") or 0))


def build_record(topic: str, payload: bytes, qos: int, retain: bool, receive_time: datetime,
                 validation: ValidationResult | None = None) -> dict[str, Any]:
    """Raw JSONL record for one MQTT message. Never raises for any payload content."""
    rec: dict[str, Any] = {
        "receive_time": to_iso_z(receive_time),
        "topic": topic,
        "qos": qos,
        "retain": bool(retain),
        "payload_bytes": len(payload),
    }
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        rec.update(valid_json=False, error=f"payload is not UTF-8: {exc.reason} at byte {exc.start}",
                   payload_base64=base64.b64encode(payload[:MAX_RAW_CHARS]).decode("ascii"))
    else:
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            rec.update(valid_json=False, error=f"invalid JSON: {exc.msg} (line {exc.lineno} col {exc.colno})",
                       payload_raw=text[:MAX_RAW_CHARS])
        else:
            rec.update(valid_json=True, payload=obj)
            if not isinstance(obj, dict):
                rec["note"] = f"JSON value is a {type(obj).__name__}, not an object"
    if validation is not None:
        rec["valid"] = validation.valid
        if validation.reason:
            rec["invalid_reason"] = validation.reason
        rec["message_type"] = validation.message_type
    return rec


class DailyJsonlWriter:
    """Appends records to <dir>/<prefix>_YYYYMMDD.jsonl (UTC day), flushing every line."""

    def __init__(self, directory: Path, prefix: str = "mqtt_raw") -> None:
        self.directory = directory
        self.prefix = prefix
        self._day: str | None = None
        self._fh: TextIO | None = None
        directory.mkdir(parents=True, exist_ok=True)

    def path_for(self, when: datetime) -> Path:
        return self.directory / f"{self.prefix}_{when.strftime('%Y%m%d')}.jsonl"

    def write(self, record: dict[str, Any], when: datetime) -> Path:
        day = when.strftime("%Y%m%d")
        if day != self._day or self._fh is None:
            self.close()
            self._fh = self.path_for(when).open("a", encoding="utf-8")
            self._day = day
        self._fh.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        self._fh.flush()
        return self.path_for(when)

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None


def message_from_validation(topic: str, payload: bytes, receive_time: str,
                            result: ValidationResult | None, arrival: int = 0) -> IngestedMessage:
    obj = result.payload if result is not None else None
    return IngestedMessage(topic=topic, receive_time=receive_time, valid=bool(result and result.valid),
                           message_type=result.message_type if result else None,
                           payload=obj if isinstance(obj, dict) else None,
                           reason=result.reason if result else "not validated", payload_bytes=len(payload),
                           raw=payload, arrival=arrival)


class Ingestion:
    """MQTT callbacks + per-message pipeline (raw log -> validate -> internal queue).

    `store` (optional) is kept for direct use without a queue: when `out_queue` is None the message is
    stored synchronously, as before Task 3.1 (used by tests and simple tools)."""

    def __init__(self, writer: DailyJsonlWriter | None, store: MessageStore | None, validator: MessageValidator | None,
                 topic: str, qos: int, log_every: int = 1, out_queue: queue.Queue[IngestedMessage] | None = None,
                 skip_topics: tuple[str, ...] = ()) -> None:
        self.writer = writer
        self.store = store
        self.validator = validator
        self.topic = topic
        self.qos = qos
        self.log_every = max(1, log_every)
        self.queue = out_queue
        self.skip_topics = skip_topics
        self.received = 0
        self.valid = 0
        self.invalid = 0
        self.errors = 0
        self.dropped = 0

    def on_connect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any) -> None:
        if reason_code.is_failure:
            log.error("connect refused by broker: %s (check credentials/ACL)", reason_code)
            return
        log.info("connected (session_present=%s); subscribing to %s", getattr(flags, "session_present", "?"), self.topic)
        client.subscribe(self.topic, qos=self.qos)

    def on_subscribe(self, client: mqtt.Client, userdata: Any, mid: int, reason_codes: Any, properties: Any) -> None:
        log.info("subscription acknowledged: %s", [str(rc) for rc in reason_codes])

    def on_disconnect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any) -> None:
        log.warning("disconnected (%s); reconnecting automatically", reason_code)

    def handle(self, topic: str, payload: bytes, qos: int = 0, retain: bool = False) -> None:
        """Process one message. Must never raise."""
        try:
            if topic in self.skip_topics:
                return
            now = utc_now()
            rt = to_iso_z(now)
            self.received += 1
            result = self.validator.validate(topic, payload) if self.validator else None
            if self.writer is not None:
                try:
                    self.writer.write(build_record(topic, payload, qos, retain, now, result), now)
                except Exception:  # noqa: BLE001 - raw log failure must not stop storage / detection
                    self.errors += 1
                    log.exception("raw JSONL write failed (error #%d)", self.errors)
            if result is None:
                return
            msg = message_from_validation(topic, payload, rt, result, arrival=self.received)
            if result.valid:
                self.valid += 1
                if self.received % self.log_every == 0:
                    log.info("rx #%d %s seq=%s ok", self.received, result.message_type, result.sequence,
                             extra={"run_id": msg.run_id})
            else:
                self.invalid += 1
                log.warning("rx #%d %s INVALID: %s", self.received, topic, result.reason, extra={"run_id": msg.run_id})
            if self.queue is not None:
                try:
                    self.queue.put_nowait(msg)
                except queue.Full:
                    self.dropped += 1
                    if self.dropped == 1 or self.dropped % 1000 == 0:
                        log.error("internal queue full: %d message(s) dropped so far", self.dropped)
            elif self.store is not None:
                store_message(self.store, msg)
        except Exception:  # noqa: BLE001 - the service must survive anything
            self.errors += 1
            log.exception("failed to process message on %s (error #%d); continuing", topic, self.errors)

    def on_message(self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        self.handle(msg.topic, msg.payload, msg.qos, msg.retain)


def store_message(store: MessageStore, msg: IngestedMessage) -> None:
    if msg.valid and msg.payload is not None:
        store.insert_valid(msg.message_type or "", msg.topic, msg.receive_time, msg.payload, msg.arrival or None)
    else:
        store.insert_invalid(msg.topic, msg.receive_time, msg.reason or "invalid", msg.raw, msg.message_type,
                             (msg.payload or {}).get("device_id") if msg.payload else None, msg.sequence,
                             msg.arrival or None)


class QueueWorker(threading.Thread):
    """Consumes the internal queue and calls `sink(msg)` for each message; a sink error is logged and
    counted, never fatal. `stop()` drains what is already queued, then ends."""

    _STOP = object()

    def __init__(self, q: queue.Queue[Any], sink: Callable[[IngestedMessage], None], name: str) -> None:
        super().__init__(name=name, daemon=True)
        self.q = q
        self.sink = sink
        self.processed = 0
        self.errors = 0

    def run(self) -> None:
        while True:
            item = self.q.get()
            if item is self._STOP:
                return
            try:
                self.sink(item)
                self.processed += 1
            except Exception:  # noqa: BLE001
                self.errors += 1
                log.exception("sink %s failed on %s (error #%d); continuing", self.name, item.topic, self.errors)

    def stop(self, timeout: float = 30.0) -> None:
        self.q.put(self._STOP)
        self.join(timeout)


def make_client(cfg: AppConfig, creds: MqttCredentials, client_id: str, ing: Ingestion) -> mqtt.Client:
    """Persistent-session client: QoS 1 messages that arrive while the service is down are queued by the
    broker and delivered on reconnect."""
    client = mqtt.Client(callback_api_version=CallbackAPIVersion.VERSION2, client_id=client_id,
                         clean_session=False, protocol=mqtt.MQTTv311)
    client.username_pw_set(creds.username, creds.password)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.on_connect = ing.on_connect
    client.on_subscribe = ing.on_subscribe
    client.on_disconnect = ing.on_disconnect
    client.on_message = ing.on_message
    return client
