"""Minimal MQTT TEST publisher (Task 0.3, first milestone).

Publishes a SYNTHETIC test temperature (4.0 degC + seeded Gaussian noise) to the primary
temperature topic every `publish_interval_s` seconds, as MQTT user `simulator`.
This is NOT the refrigerator model (that is Task 1.1); it only proves PC -> Pi messaging.

Payload: {"device_id", "run_id", "sequence", "timestamp", "temperature_c"}
Every sent payload is also appended to a local JSONL log (experiments/logs/test_publisher/).

Usage (from the repo root, venv active):
    python -m pc.tools.test_publisher                    # run until Ctrl+C
    python -m pc.tools.test_publisher --duration-s 130   # run ~2 min
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import signal
import sys
import time
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from shared.config_loader import AppConfig, ConfigError, MqttCredentials, load_config, load_credentials
from shared.timeutil import utc_now, utc_now_iso

log = logging.getLogger("test_publisher")

BASE_TEMPERATURE_C = 4.0
NOISE_STD_C = 0.1


def make_run_id(prefix: str = "test") -> str:
    return f"{prefix}-{utc_now().strftime('%Y%m%dT%H%M%SZ')}"


def build_payload(device_id: str, run_id: str, sequence: int, timestamp: str, temperature_c: float) -> dict[str, Any]:
    return {
        "device_id": device_id,
        "run_id": run_id,
        "sequence": sequence,
        "timestamp": timestamp,
        "temperature_c": round(temperature_c, 3),
    }


class SyntheticTemperature:
    """Seeded synthetic test values (reproducible for a given seed)."""

    def __init__(self, seed: int, base_c: float = BASE_TEMPERATURE_C, std_c: float = NOISE_STD_C) -> None:
        self._rng = random.Random(seed)
        self._base = base_c
        self._std = std_c

    def next(self) -> float:
        return self._base + self._rng.gauss(0.0, self._std)


class TestPublisher:
    def __init__(
        self,
        cfg: AppConfig,
        creds: MqttCredentials,
        run_id: str,
        interval_s: float,
        seed: int,
        host: str,
        port: int,
        sent_log: Path,
    ) -> None:
        self.cfg = cfg
        self.run_id = run_id
        self.interval_s = interval_s
        self.host, self.port = host, port
        self.topic = cfg.topic("primary")
        self.values = SyntheticTemperature(seed)
        self.sequence = 0
        self.sent_log = sent_log
        self._stop = False
        self._connected = False

        self.client = mqtt.Client(
            callback_api_version=CallbackAPIVersion.VERSION2,
            client_id=f"coldchain-test-publisher-{run_id}",
            protocol=mqtt.MQTTv311,
        )
        self.client.username_pw_set(creds.username, creds.password)
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect

    # --- paho callbacks (run in the network thread) ---
    def _on_connect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any) -> None:
        if reason_code.is_failure:
            log.error("connect refused by broker: %s (check credentials/ACL)", reason_code)
            return
        self._connected = True
        log.info("connected to %s:%d as %s", self.host, self.port, client.username)

    def _on_disconnect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any) -> None:
        was = self._connected
        self._connected = False
        if not self._stop and was:
            log.warning("disconnected (%s); paho will reconnect automatically", reason_code)

    # --- control ---
    def request_stop(self, *_: Any) -> None:
        self._stop = True

    def publish_one(self) -> dict[str, Any]:
        self.sequence += 1
        payload = build_payload(self.cfg.device_id, self.run_id, self.sequence, utc_now_iso(), self.values.next())
        info = self.client.publish(self.topic, json.dumps(payload, separators=(",", ":")), qos=self.cfg.broker.qos)
        if info.rc == mqtt.MQTT_ERR_SUCCESS:
            log.info("published seq=%d temperature_c=%.3f", payload["sequence"], payload["temperature_c"])
        elif info.rc == mqtt.MQTT_ERR_NO_CONN:
            log.warning("offline: seq=%d queued, will be sent after reconnect (QoS %d)", payload["sequence"], self.cfg.broker.qos)
        else:
            log.error("publish failed for seq=%d: %s", payload["sequence"], mqtt.error_string(info.rc))
        with self.sent_log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"topic": self.topic, "publish_rc": info.rc, "payload": payload}) + "\n")
        return payload

    def _sleep_until(self, deadline: float) -> None:
        # short sleeps so Ctrl+C is handled promptly on Windows too
        while not self._stop:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(0.2, remaining))

    def run(self, count: int | None = None, duration_s: float | None = None) -> int:
        self.sent_log.parent.mkdir(parents=True, exist_ok=True)
        log.info("run_id=%s topic=%s interval=%.1fs sent_log=%s", self.run_id, self.topic, self.interval_s, self.sent_log)
        self.client.connect_async(self.host, self.port, keepalive=self.cfg.broker.keepalive_s)
        self.client.loop_start()
        start = time.monotonic()
        try:
            # brief wait for the first connection; publishing still works offline (queued)
            self._wait_connected(5)
            start = time.monotonic()
            n = 0
            while not self._stop:
                if count is not None and n >= count:
                    break
                if duration_s is not None and time.monotonic() - start >= duration_s:
                    break
                self.publish_one()
                n += 1
                # fixed schedule (no drift): k-th message at start + k*interval
                self._sleep_until(start + n * self.interval_s)
        except KeyboardInterrupt:
            log.info("Ctrl+C received")
        finally:
            self._shutdown()
        log.info("stopped after %d messages (last sequence=%d)", self.sequence, self.sequence)
        return self.sequence

    def _wait_connected(self, timeout_s: float) -> bool:
        deadline = time.monotonic() + timeout_s
        while not self._connected and not self._stop and time.monotonic() < deadline:
            time.sleep(0.1)
        if not self._connected:
            log.warning("not connected after %.0fs; continuing, messages are queued until the broker is reachable", timeout_s)
        return self._connected

    def _shutdown(self) -> None:
        self._stop = True
        # give in-flight QoS1 messages a moment to be acknowledged
        deadline = time.monotonic() + 3
        while self._connected and self.client.want_write() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.client.disconnect()
        self.client.loop_stop()
        log.info("disconnected cleanly")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Publish synthetic TEST temperatures to the Pi broker (Task 0.3).")
    p.add_argument("--config", help="YAML config (default shared/config/default.yaml)")
    p.add_argument("--secrets", help="secrets env file (default shared/config/secrets.env)")
    p.add_argument("--host", help="broker host (default: broker.host from config)")
    p.add_argument("--port", type=int, help="broker port (default: broker.port)")
    p.add_argument("--interval", type=float, help="seconds between messages (default: publish_interval_s)")
    p.add_argument("--count", type=int, help="stop after N messages")
    p.add_argument("--duration-s", type=float, help="stop after this many seconds")
    p.add_argument("--seed", type=int, default=42, help="RNG seed for the synthetic values (default 42)")
    p.add_argument("--run-id", help="run id (default test-<UTC timestamp>)")
    p.add_argument("--log-level", default="INFO")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s.%(msecs)03dZ %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    logging.Formatter.converter = time.gmtime  # log timestamps in UTC
    try:
        cfg = load_config(args.config)
        creds = load_credentials("simulator", args.secrets)
    except ConfigError as exc:
        log.error("%s", exc)
        return 2
    run_id = args.run_id or make_run_id()
    pub = TestPublisher(
        cfg=cfg,
        creds=creds,
        run_id=run_id,
        interval_s=args.interval or cfg.publish_interval_s,
        seed=args.seed,
        host=args.host or cfg.broker.host,
        port=args.port or cfg.broker.port,
        sent_log=cfg.path("pc_publisher_log_dir") / f"{run_id}.jsonl",
    )
    signal.signal(signal.SIGINT, pub.request_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, pub.request_stop)
    pub.run(count=args.count, duration_s=args.duration_s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
