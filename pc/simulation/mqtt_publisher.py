"""MQTT publishing for the simulator (kept separate from the pure model).

TelemetryPublisher owns the paho client and the message envelope:
  - sequence: per topic, starting at 1, +1 per message (monotonic)
  - timestamp: UTC WALL-CLOCK time at publish (even when speedup > 1)
  - sim_time_s, device_id, run_id
QoS 1, automatic reconnect, and messages published while offline are queued by paho.
`close()` waits for outstanding acknowledgements.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Protocol

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from shared.config_loader import MqttCredentials
from shared.timeutil import utc_now_iso

log = logging.getLogger("sim_publisher")


class Transport(Protocol):
    """What the runner needs from a publisher (lets tests use a fake)."""

    def publish(self, topic: str, payload: str) -> int: ...
    def close(self) -> None: ...


class MqttTransport:
    def __init__(self, host: str, port: int, creds: MqttCredentials, client_id: str, qos: int = 1,
                 keepalive_s: int = 60) -> None:
        self.host, self.port, self.qos = host, port, qos
        self._connected = False
        self._closing = False
        self._lock = threading.Lock()
        self._pending: set[int] = set()
        self._early_acks: set[int] = set()
        self.acked = 0
        self.client = mqtt.Client(callback_api_version=CallbackAPIVersion.VERSION2, client_id=client_id,
                                  protocol=mqtt.MQTTv311)
        self.client.username_pw_set(creds.username, creds.password)
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.max_queued_messages_set(0)  # unlimited offline queue
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_publish = self._on_publish
        self.client.connect_async(host, port, keepalive=keepalive_s)
        self.client.loop_start()

    def _on_connect(self, client: mqtt.Client, userdata: Any, flags: Any, rc: Any, props: Any) -> None:
        if rc.is_failure:
            log.error("broker refused connection: %s (check credentials/ACL)", rc)
            return
        self._connected = True
        log.info("connected to %s:%d as %s", self.host, self.port, client.username)

    def _on_disconnect(self, client: mqtt.Client, userdata: Any, flags: Any, rc: Any, props: Any) -> None:
        if self._connected and not self._closing:
            log.warning("disconnected (%s); reconnecting automatically", rc)
        self._connected = False

    def _on_publish(self, client: mqtt.Client, userdata: Any, mid: int, rc: Any, props: Any) -> None:
        # The ack can arrive before publish() has recorded the mid -> remember it as "early".
        with self._lock:
            if mid in self._pending:
                self._pending.discard(mid)
            else:
                self._early_acks.add(mid)
            self.acked += 1

    def wait_connected(self, timeout_s: float) -> bool:
        deadline = time.monotonic() + timeout_s
        while not self._connected and time.monotonic() < deadline:
            time.sleep(0.05)
        return self._connected

    def publish(self, topic: str, payload: str) -> int:
        info = self.client.publish(topic, payload, qos=self.qos)
        if self.qos > 0:
            with self._lock:
                if info.mid in self._early_acks:
                    self._early_acks.discard(info.mid)
                else:
                    self._pending.add(info.mid)
        if info.rc not in (mqtt.MQTT_ERR_SUCCESS, mqtt.MQTT_ERR_NO_CONN):
            log.error("publish to %s failed: %s", topic, mqtt.error_string(info.rc))
        return info.rc

    def close(self, timeout_s: float = 30.0) -> None:
        deadline = time.monotonic() + timeout_s
        while self._pending and time.monotonic() < deadline:
            time.sleep(0.05)
        if self._pending:
            log.warning("%d message(s) not acknowledged before shutdown", len(self._pending))
        self._closing = True
        self.client.disconnect()
        self.client.loop_stop()

    @property
    def unacked(self) -> int:
        return len(self._pending)


class TelemetryPublisher:
    """Adds the message envelope and per-topic sequences, then hands JSON to a Transport."""

    def __init__(self, transport: Transport, topics: dict[str, str], device_id: str, run_id: str) -> None:
        self.transport = transport
        self.topics = topics
        self.device_id = device_id
        self.run_id = run_id
        self.sequences: dict[str, int] = {}

    def build(self, topic_name: str, sim_time_s: float, values: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Create the next message for a topic (consumes a sequence number) without sending it."""
        seq = self.sequences.get(topic_name, 0) + 1
        self.sequences[topic_name] = seq
        payload = {
            "device_id": self.device_id,
            "run_id": self.run_id,
            "sequence": seq,
            "timestamp": utc_now_iso(),
            "sim_time_s": sim_time_s,
            **values,
        }
        return self.topics[topic_name], payload

    def send(self, topic: str, payload: dict[str, Any]) -> int:
        return self.transport.publish(topic, json.dumps(payload, separators=(",", ":")))

    def publish(self, topic_name: str, sim_time_s: float, values: dict[str, Any]) -> tuple[str, dict[str, Any], int]:
        topic, payload = self.build(topic_name, sim_time_s, values)
        return topic, payload, self.send(topic, payload)
