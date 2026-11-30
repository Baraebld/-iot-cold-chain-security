"""Ingest service for the Raspberry Pi (systemd unit coldchain-ingest; Task 1.2, refactored in Task 3.1).

Subscribes as MQTT user `detector` to lab/fridge01/# with its own persistent session. Every message goes
through the shared pipeline (raspberry_pi/mqtt/ingestion.py): raw JSONL log -> validation -> internal
queue. A worker thread stores each queued message in SQLite ~/coldchain/data/coldchain.db (the per-topic
table if valid, else invalid_messages with the reason). No detection happens here: the detection service
(raspberry_pi.detection.service) is a separate process, so it can crash or be killed without stopping
ingestion.

Usage on the Pi (normally run by systemd, see raspberry_pi/services/):
    COLDCHAIN_SECRETS=~/coldchain/config/secrets.env \\
      ~/coldchain/venv/bin/python -m raspberry_pi.mqtt.subscriber
"""

from __future__ import annotations

import argparse
import logging
import queue
import signal
import sys
from pathlib import Path
from typing import Any

from raspberry_pi import jsonlog
from raspberry_pi.mqtt.ingestion import (  # noqa: F401 - re-exported for older imports
    QUEUE_MAX, DailyJsonlWriter, IngestedMessage, Ingestion, QueueWorker, build_record, make_client, store_message,
)
from raspberry_pi.mqtt.storage import MessageStore
from shared.config_loader import ConfigError, load_config, load_credentials
from shared.message_schemas import MessageValidator

log = logging.getLogger("ingest")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Validate and store every MQTT message under lab/fridge01/#.")
    p.add_argument("--config", help="YAML config (default shared/config/default.yaml)")
    p.add_argument("--secrets", help="secrets env file (default $COLDCHAIN_SECRETS or shared/config/secrets.env)")
    p.add_argument("--host", help="broker host (default: broker.pi_local_host)")
    p.add_argument("--port", type=int, help="broker port (default: broker.port)")
    p.add_argument("--topic", help="subscription filter (default: topics.all)")
    p.add_argument("--data-dir", help="raw JSONL directory (default: paths.pi_raw_data_dir)")
    p.add_argument("--db", help="SQLite path (default: paths.pi_db_path)")
    p.add_argument("--log-dir", help="JSON log directory (default: <db dir>/logs)")
    p.add_argument("--client-id", default="coldchain-pi-ingestion")
    p.add_argument("--log-every", type=int, default=30, help="log every Nth valid message (invalid: always)")
    p.add_argument("--log-level", default="INFO")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        cfg = load_config(args.config)
        db_path = Path(args.db).expanduser() if args.db else cfg.path("pi_db_path")
        jsonlog.setup("coldchain-ingest", args.log_level,
                      Path(args.log_dir).expanduser() if args.log_dir else db_path.parent / "logs")
        creds = load_credentials("detector", args.secrets)
        validator = MessageValidator(cfg)
    except ConfigError as exc:
        logging.basicConfig()
        log.error("%s", exc)
        return 2

    data_dir = Path(args.data_dir).expanduser() if args.data_dir else cfg.path("pi_raw_data_dir")
    host = args.host or cfg.broker.pi_local_host
    port = args.port or cfg.broker.port
    store = MessageStore(db_path)
    q: queue.Queue[IngestedMessage] = queue.Queue(maxsize=QUEUE_MAX)
    ing = Ingestion(DailyJsonlWriter(data_dir), store, validator, args.topic or cfg.topic("all"), cfg.broker.qos,
                    log_every=args.log_every, out_queue=q)
    worker = QueueWorker(q, lambda m: store_message(store, m), name="storage")
    worker.start()
    client = make_client(cfg, creds, args.client_id, ing)

    def _stop(signum: int, _frame: Any) -> None:
        log.info("signal %d received, shutting down", signum)
        client.disconnect()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    log.info("ingesting %s from %s:%d -> raw %s, db %s", ing.topic, host, port, data_dir, db_path)
    client.connect_async(host, port, keepalive=cfg.broker.keepalive_s)
    client.loop_forever(retry_first_connection=True)
    worker.stop()
    ing.writer.close() if ing.writer else None
    store.close()
    log.info("stopped: received=%d valid=%d invalid=%d dropped=%d errors=%d stored=%d storage_errors=%d",
             ing.received, ing.valid, ing.invalid, ing.dropped, ing.errors, worker.processed, worker.errors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
