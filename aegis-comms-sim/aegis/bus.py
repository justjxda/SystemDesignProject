"""Thin wrapper over paho-mqtt so every component talks to the broker the same way."""
import json
import threading
import uuid

import paho.mqtt.client as mqtt

from . import config as C


class Bus:
    def __init__(self, name, host=None, port=None):
        self.name = name
        self.host = host or C.BROKER_HOST
        self.port = port or C.BROKER_PORT
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=f"{name}-{uuid.uuid4().hex[:6]}")
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.handlers = []          # (topic_filter, fn)
        self.connected = threading.Event()

    def subscribe(self, topic, fn):
        self.handlers.append((topic, fn))
        if self.connected.is_set():
            self.client.subscribe(topic)

    def publish(self, topic, payload, qos=0, retain=False):
        if not isinstance(payload, (str, bytes)):
            payload = json.dumps(payload)
        self.client.publish(topic, payload, qos=qos, retain=retain)

    def start(self, timeout=10):
        self.client.connect(self.host, self.port, keepalive=30)
        self.client.loop_start()
        if not self.connected.wait(timeout):
            raise ConnectionError(f"{self.name}: cannot reach MQTT broker at {self.host}:{self.port}")
        return self

    def stop(self):
        self.client.loop_stop()
        self.client.disconnect()

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        for topic, _ in self.handlers:
            client.subscribe(topic)
        self.connected.set()

    def _on_message(self, client, userdata, msg):
        for topic, fn in self.handlers:
            if mqtt.topic_matches_sub(topic, msg.topic):
                try:
                    fn(msg.topic, msg.payload)
                except Exception as e:  # never let one bad message kill the radio
                    print(f"[{self.name}] handler error on {msg.topic}: {e!r}")


def loads(payload):
    try:
        return json.loads(payload)
    except (ValueError, TypeError):
        return None
