"""MQTT side of the reference-coupled mode: subscribe to the PHYSICAL ESP8266/DHT11 reference topic as the
read-only user `simreader` and feed valid readings into a ReferenceSmoother (Task 3.2).

Only messages that pass the shared JSON schema, come from the configured reference device and have
sensor_status "ok" are used; everything else is counted as rejected (never used to drive the simulator).
"""

from __future__ import annotations

import logging
import time
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from pc.simulation.reference_coupling import ReferenceReading, ReferenceSmoother
from shared.config_loader import MqttCredentials
from shared.message_schemas import MessageValidator
from shared.timeutil import utc_now_iso

log = logging.getLogger("reference_subscriber")


def parse_reference(payload: bytes, topic: str, validator: MessageValidator, device_ids: list[str],
                    received_monotonic_s: float, receive_time: str) -> ReferenceReading | None:
    """A usable reading, or None (invalid / other device / status not ok)."""
    res = validator.validate(topic, payload)  # schema + known_devices (shared/config/default.yaml)
    if not res.valid or not isinstance(res.payload, dict):
        return None
    obj: dict[str, Any] = res.payload
    if obj.get("device_id") not in device_ids or obj.get("sensor_status") != "ok":
        return None
    return ReferenceReading(received_monotonic_s, receive_time, float(obj["temperature_c"]), str(obj["boot_id"]),
                            int(obj["sequence"]), obj.get("timestamp"))


class ReferenceSubscriber:
    def __init__(self, host: str, port: int, creds: MqttCredentials, topic: str, device_ids: list[str],
                 smoother: ReferenceSmoother, client_id: str, validator: MessageValidator) -> None:
        self.topic, self.device_ids, self.smoother = topic, device_ids, smoother
        self.validator = validator
        self.connected = False
        self.client = mqtt.Client(callback_api_version=CallbackAPIVersion.VERSION2, client_id=client_id,
                                  protocol=mqtt.MQTTv311)
        self.client.username_pw_set(creds.username, creds.password)
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.connect_async(host, port, keepalive=60)
        self.client.loop_start()

    def _on_connect(self, client: mqtt.Client, userdata: Any, flags: Any, rc: Any, props: Any) -> None:
        if rc.is_failure:
            log.error("broker refused simreader connection: %s", rc)
            return
        self.connected = True
        client.subscribe(self.topic, qos=1)
        log.info("subscribed to %s as simreader", self.topic)

    def _on_disconnect(self, client: mqtt.Client, userdata: Any, flags: Any, rc: Any, props: Any) -> None:
        self.connected = False
        log.warning("simreader disconnected (%s); paho reconnects", rc)

    def _on_message(self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        r = parse_reference(msg.payload, msg.topic, self.validator, self.device_ids, time.monotonic(), utc_now_iso())
        if r is None:
            self.smoother.reject()
        else:
            self.smoother.add(r)

    def wait_first_reading(self, timeout_s: float) -> bool:
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            if self.smoother.received:
                return True
            time.sleep(0.2)
        return False

    def close(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()
