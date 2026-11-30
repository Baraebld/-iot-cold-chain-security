"""MQTT ingestion service for the Raspberry Pi (Task 1.2; raw logger since Task 0.3).

Subscribes as MQTT user `detector` to lab/fridge01/# and, for EVERY message:
  1. records receive_time (UTC, Pi clock)
  2. appends it to the raw JSONL log ~/coldchain/data/raw/mqtt_raw_YYYYMMDD.jsonl (always,
     before any validation, so nothing is ever lost)
  3. validates it (shared/message_schemas.py: topic, UTF-8, strict JSON, JSON Schema,
     timestamp, known device_id)
  4. stores it in SQLite ~/coldchain/data/coldchain.db: the per-topic table if valid,
     else invalid_messages with the reason

The handler never raises: storage errors are logged and counted, and the service keeps running.
No detection happens here (Part 3).

Usage on the Pi:
    COLDCHAIN_SECRETS=~/coldchain/config/secrets.env \
      ~/coldchain/venv/bin/python -m raspberry_pi.mqtt.subscriber
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import signal
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from raspberry_pi.mqtt.storage import MessageStore
from shared.config_loader import ConfigError, load_config, load_credentials
from shared.message_schemas import MessageValidator, ValidationResult
from shared.timeutil import to_iso_z, utc_now

log = logging.getLogger("ingestion")

MAX_RAW_CHARS = 4096  # cap stored raw text of undecodable/unparseable payloads in JSONL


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
    return rec


class DailyJsonlWriter:
    """Appends records to <dir>/mqtt_raw_YYYYMMDD.jsonl (UTC day), flushing every line."""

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


class Ingestion:
    """MQTT callbacks + per-message pipeline (raw log -> validate -> store)."""

    def __init__(self, writer: DailyJsonlWriter, store: MessageStore | None, validator: MessageValidator | None,
                 topic: str, qos: int, log_every: int = 1) -> None:
        self.writer = writer
        self.store = store
        self.validator = validator
        self.topic = topic
        self.qos = qos
        self.log_every = max(1, log_every)
        self.received = 0
        self.valid = 0
        self.invalid = 0
        self.errors = 0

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
            now = utc_now()
            rt = to_iso_z(now)
            self.received += 1
            result = self.validator.validate(topic, payload) if self.validator else None
            try:
                self.writer.write(build_record(topic, payload, qos, retain, now, result), now)
            except Exception:  # noqa: BLE001 - raw log failure must not stop DB storage
                self.errors += 1
                log.exception("raw JSONL write failed (error #%d)", self.errors)
            if result is None:
                return
            if result.valid:
                self.valid += 1
                if self.store:
                    self.store.insert_valid(result.message_type or "", topic, rt, result.payload)
                if self.received % self.log_every == 0:
                    log.info("rx #%d %s seq=%s ok", self.received, result.message_type, result.sequence)
            else:
                self.invalid += 1
                if self.store:
                    self.store.insert_invalid(topic, rt, result.reason or "invalid", payload, result.message_type,
                                              result.device_id, result.sequence)
                log.warning("rx #%d %s INVALID: %s", self.received, topic, result.reason)
        except Exception:  # noqa: BLE001 - the service must survive anything
            self.errors += 1
            log.exception("failed to process message on %s (error #%d); continuing", topic, self.errors)

    def on_message(self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        self.handle(msg.topic, msg.payload, msg.qos, msg.retain)



def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Validate and store every MQTT message under lab/fridge01/# (Task 1.2).")
    p.add_argument("--config", help="YAML config (default shared/config/default.yaml)")
    p.add_argument("--secrets", help="secrets env file (default $COLDCHAIN_SECRETS or shared/config/secrets.env)")
    p.add_argument("--host", help="broker host (default: broker.pi_local_host)")
    p.add_argument("--port", type=int, help="broker port (default: broker.port)")
    p.add_argument("--topic", help="subscription filter (default: topics.all)")
    p.add_argument("--data-dir", help="raw JSONL directory (default: paths.pi_raw_data_dir)")
    p.add_argument("--db", help="SQLite path (default: paths.pi_db_path)")
    p.add_argument("--client-id", default="coldchain-pi-ingestion")
    p.add_argument("--log-every", type=int, default=30, help="log every Nth valid message (invalid: always)")
    p.add_argument("--log-level", default="INFO")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=args.log_level.upper(),
                        format="%(asctime)s.%(msecs)03dZ %(levelname)s %(name)s: %(message)s",
                        datefmt="%Y-%m-%dT%H:%M:%S")
    logging.Formatter.converter = time.gmtime
    try:
        cfg = load_config(args.config)
        creds = load_credentials("detector", args.secrets)
        validator = MessageValidator(cfg)
    except ConfigError as exc:
        log.error("%s", exc)
        return 2

    data_dir = Path(args.data_dir).expanduser() if args.data_dir else cfg.path("pi_raw_data_dir")
    db_path = Path(args.db).expanduser() if args.db else cfg.path("pi_db_path")
    host = args.host or cfg.broker.pi_local_host
    port = args.port or cfg.broker.port
    store = MessageStore(db_path)
    ing = Ingestion(DailyJsonlWriter(data_dir), store, validator, args.topic or cfg.topic("all"), cfg.broker.qos,
                    log_every=args.log_every)

    # Persistent session: QoS1 messages arriving while the service is briefly down are queued
    # by the broker and delivered on reconnect.
    client = mqtt.Client(callback_api_version=CallbackAPIVersion.VERSION2, client_id=args.client_id,
                         clean_session=False, protocol=mqtt.MQTTv311)
    client.username_pw_set(creds.username, creds.password)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.on_connect = ing.on_connect
    client.on_subscribe = ing.on_subscribe
    client.on_disconnect = ing.on_disconnect
    client.on_message = ing.on_message

    def _stop(signum: int, _frame: Any) -> None:
        log.info("signal %d received, shutting down", signum)
        client.disconnect()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    log.info("ingesting %s from %s:%d -> raw %s, db %s", ing.topic, host, port, data_dir, db_path)
    client.connect_async(host, port, keepalive=cfg.broker.keepalive_s)
    client.loop_forever(retry_first_connection=True)
    ing.writer.close()
    store.close()
    log.info("stopped: received=%d valid=%d invalid=%d errors=%d", ing.received, ing.valid, ing.invalid, ing.errors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
