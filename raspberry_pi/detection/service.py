"""Detect service for the Raspberry Pi (systemd unit coldchain-detect), Task 3.1.

A separate process from the ingest service, with its own MQTT session (user `detector`, client id
coldchain-pi-detection, persistent session: the broker queues QoS 1 messages while it restarts).
Pipeline:
    MQTT -> Ingestion (validate, same code as the ingest service) -> internal queue -> worker thread:
        1. append the message to <data>/detect/detect_input_YYYYMMDD.jsonl (exact detection input, the
           source for an offline replay that is identical to live: raspberry_pi.tools.replay_detect)
        2. DetectionEngine.process(msg) -> alerts -> LiveAlertSink (alerts JSONL, SQLite alerts table,
           MQTT lab/fridge01/security/alerts)
Its own alerts coming back from the broker are not fed to the detectors.

If the previous run of this service did not stop cleanly (crash, kill -9, power loss), a
`detector_health` alert says so at start-up. Detection never touches the broker's configuration or process.

    COLDCHAIN_SECRETS=~/coldchain/config/secrets.env ~/coldchain/venv/bin/python -m raspberry_pi.detection.service
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import signal
import sys
import threading
from pathlib import Path
from typing import Any

from raspberry_pi import jsonlog
from raspberry_pi.alerts.sink import LiveAlertSink
from raspberry_pi.detection.engine import DetectionEngine
from raspberry_pi.detection.registry import load_detection_config
from raspberry_pi.mqtt.ingestion import QUEUE_MAX, DailyJsonlWriter, IngestedMessage, Ingestion, QueueWorker, make_client
from raspberry_pi.mqtt.storage import MessageStore
from shared.config_loader import ConfigError, load_config, load_credentials
from shared.message_schemas import MessageValidator
from shared.timeutil import utc_now, utc_now_iso

log = logging.getLogger("detect")
TICK_TOPIC = "$coldchain/tick"  # internal only, never an MQTT topic


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Pi detection service: detectors on every message, alerts out.")
    p.add_argument("--config", help="YAML config (default shared/config/default.yaml)")
    p.add_argument("--detection-config", help="detectors (default raspberry_pi/config/detection.yaml)")
    p.add_argument("--secrets", help="secrets env file (default $COLDCHAIN_SECRETS or shared/config/secrets.env)")
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.add_argument("--db", help="SQLite path (default: paths.pi_db_path)")
    p.add_argument("--data-dir", help="detection data dir (default: <db dir>/detect)")
    p.add_argument("--log-dir", help="JSON log directory (default: <db dir>/logs)")
    p.add_argument("--client-id", default="coldchain-pi-detection")
    p.add_argument("--fault-inject", default=os.environ.get("COLDCHAIN_FAULT_INJECT") or None,
                   metavar="DETECTOR[:AFTER_N]", help="TEST FLAG (Task 3.6): make DETECTOR raise after AFTER_N "
                   "messages to demonstrate isolation (env COLDCHAIN_FAULT_INJECT). Never in normal operation")
    p.add_argument("--log-level", default="INFO")
    return p.parse_args(argv)


class UncleanExitMarker:
    """File that exists while the service runs; still present at start = the last run did not stop cleanly."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def start(self) -> dict[str, Any] | None:
        prev = None
        if self.path.exists():
            try:
                prev = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                prev = {"note": "unreadable marker"}
        self.path.write_text(json.dumps({"pid": os.getpid(), "started_utc": utc_now_iso()}), encoding="utf-8")
        return prev

    def clean_stop(self) -> None:
        self.path.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        cfg = load_config(args.config)
        db_path = Path(args.db).expanduser() if args.db else cfg.path("pi_db_path")
        jsonlog.setup("coldchain-detect", args.log_level,
                      Path(args.log_dir).expanduser() if args.log_dir else db_path.parent / "logs")
        dcfg = load_detection_config(args.detection_config)
        creds = load_credentials("detector", args.secrets)
        validator = MessageValidator(cfg)
    except ConfigError as exc:
        logging.basicConfig()
        log.error("%s", exc)
        return 2

    data_dir = Path(args.data_dir).expanduser() if args.data_dir else db_path.parent / "detect"
    data_dir.mkdir(parents=True, exist_ok=True)
    alerts_topic = cfg.topic("alerts")
    store = MessageStore(db_path)
    q: queue.Queue[IngestedMessage] = queue.Queue(maxsize=QUEUE_MAX)
    ing = Ingestion(None, None, validator, cfg.topic("all"), cfg.broker.qos, log_every=10**9, out_queue=q,
                    skip_topics=(alerts_topic,))
    client = make_client(cfg, creds, args.client_id, ing)

    def publish(topic: str, payload: str) -> None:
        info = client.publish(topic, payload, qos=1)
        if info.rc != 0:
            raise RuntimeError(f"publish rc={info.rc}")

    sink = LiveAlertSink(alerts_topic, publish, store, data_dir / "alerts")
    detectors = dcfg.build()
    injected = None
    if args.fault_inject:
        from raspberry_pi.detection import fault_inject
        try:
            injected = fault_inject.apply(detectors, args.fault_inject)
        except ValueError as exc:
            log.error("%s", exc)
            return 2
    engine = DetectionEngine(detectors, sink, mode="live", max_errors=dcfg.max_errors_per_detector)
    inputs = DailyJsonlWriter(data_dir, prefix="detect_input")

    def detect(msg: IngestedMessage) -> None:
        try:
            inputs.write(msg.to_record(), utc_now())
        except Exception:  # noqa: BLE001 - losing the input log must not stop detection
            log.exception("detect input log write failed")
        engine.process(msg)

    worker = QueueWorker(q, detect, name="detection")
    marker = UncleanExitMarker(data_dir / "running.json")
    prev = marker.start()
    log.info("detection session %s: detectors %s from %s", engine.session_id,
             [s.det.describe() for s in engine.slots], dcfg.source_path)
    if prev is not None:
        engine.health("detection service restarted after an unclean exit (crash, kill or power loss); messages "
                      "that arrived while it was down are delivered from the broker's persistent session",
                      {"previous_start": prev, "session_id": engine.session_id}, severity="medium",
                      type_="detector_health")
    if injected is not None:
        log.warning("TEST FLAG: fault injection active %s", injected)
        engine.health(f"TEST FLAG active: detector {injected['detector']} will raise after {injected['after_n']} "
                      "messages (fault-isolation test, Task 3.6)", injected, severity="medium",
                      type_="detector_health")
    worker.start()

    stop = threading.Event()

    def stats_loop() -> None:
        while not stop.wait(dcfg.stats_interval_s):
            log.info("detection stats", extra={"stats": engine.stats(), "queue": q.qsize(), "received": ing.received,
                                               "dropped": ing.dropped, "alerts_out": sink.counts})

    threading.Thread(target=stats_loop, name="stats", daemon=True).start()

    def tick_loop() -> None:
        # Task 3.3: a `tick` every tick_interval_s goes through the same queue and input log as MQTT messages, so
        # time-based checks (no reference message for > 45 s) fire without other traffic, and replay == live
        while not stop.wait(dcfg.tick_interval_s):
            try:
                q.put_nowait(IngestedMessage(topic=TICK_TOPIC, receive_time=utc_now_iso(), valid=True,
                                             message_type="tick", payload=None))
            except queue.Full:
                pass

    if dcfg.tick_interval_s > 0:
        threading.Thread(target=tick_loop, name="tick", daemon=True).start()

    def _stop(signum: int, _frame: Any) -> None:
        log.info("signal %d received, shutting down", signum)
        client.disconnect()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    host = args.host or cfg.broker.pi_local_host
    port = args.port or cfg.broker.port
    log.info("detecting on %s from %s:%d -> alerts %s, db %s, data %s", ing.topic, host, port, alerts_topic,
             db_path, data_dir)
    client.connect_async(host, port, keepalive=cfg.broker.keepalive_s)
    try:
        client.loop_forever(retry_first_connection=True)  # returns after disconnect() (SIGTERM / SIGINT)
    finally:
        stop.set()
        worker.stop()  # drains the queue; alerts of the drain still reach the JSONL and the DB
        inputs.close()
        sink.close()
        store.close()
        marker.clean_stop()
        log.info("stopped", extra={"stats": engine.stats(), "alerts_out": sink.counts, "received": ing.received,
                                   "dropped": ing.dropped})
    return 0


if __name__ == "__main__":
    sys.exit(main())
