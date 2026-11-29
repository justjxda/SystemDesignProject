"""Simulated 900 MHz RF link ("the air"). The MQTT broker never loses data, so this
component sits between the two radios and injects loss, latency, jitter, corruption and
outages on purpose. It replaces physical radio shields for testing (ICD section 4,
question to the Program Director). Control it by publishing to sim/channel/set, e.g.
    {"preset": "degraded"}   or   {"loss_pct": 30, "latency_ms": 400}
"""
import heapq
import itertools
import random
import string
import threading
import time

from .bus import Bus, loads
from .config import Topics

PRESETS = {
    "normal":   {"loss_pct": 1,  "latency_ms": 25,  "jitter_ms": 10,  "corrupt_pct": 0, "outage": False},
    "degraded": {"loss_pct": 30, "latency_ms": 450, "jitter_ms": 100, "corrupt_pct": 2, "outage": False},
    "noisy":    {"loss_pct": 1,  "latency_ms": 25,  "jitter_ms": 10,  "corrupt_pct": 25, "outage": False},
    "lost":     {"loss_pct": 100, "latency_ms": 25, "jitter_ms": 0,   "corrupt_pct": 0, "outage": True},
}


class RFChannel:
    def __init__(self, host=None, port=None, seed=None):
        self.bus = Bus("rf-channel", host, port)
        self.rng = random.Random(seed)
        self.params = dict(PRESETS["normal"])
        self.preset = "normal"
        self.queue = []                       # (deliver_at, n, topic, payload)
        self.counter = itertools.count()
        self.cv = threading.Condition()
        self.stats = {"forwarded": 0, "dropped": 0, "corrupted": 0}
        self.running = False

    def start(self):
        self.bus.subscribe(Topics.RF_UP_TX, lambda t, p: self._transmit(Topics.RF_UP_RX, p))
        self.bus.subscribe(Topics.RF_DOWN_TX, lambda t, p: self._transmit(Topics.RF_DOWN_RX, p))
        self.bus.subscribe(Topics.SIM_CHANNEL_SET, self._on_set)
        self.bus.start()
        self.running = True
        threading.Thread(target=self._deliver_loop, daemon=True).start()
        threading.Thread(target=self._report_loop, daemon=True).start()
        return self

    def stop(self):
        self.running = False
        with self.cv:
            self.cv.notify()
        self.bus.stop()

    def _on_set(self, topic, payload):
        msg = loads(payload) or {}
        if "preset" in msg and msg["preset"] in PRESETS:
            self.params = dict(PRESETS[msg["preset"]])
            self.preset = msg["preset"]
        for k in ("loss_pct", "latency_ms", "jitter_ms", "corrupt_pct", "outage"):
            if k in msg:
                self.params[k] = msg[k]
                self.preset = "custom" if "preset" not in msg else self.preset
        self._report()

    def _transmit(self, out_topic, payload):
        p = self.params
        if p["outage"] or self.rng.random() * 100 < p["loss_pct"]:
            self.stats["dropped"] += 1
            return
        data = payload.decode(errors="replace") if isinstance(payload, bytes) else payload
        if self.rng.random() * 100 < p["corrupt_pct"]:
            data = self._corrupt(data)
            self.stats["corrupted"] += 1
        delay = max(0.0, (p["latency_ms"] + self.rng.uniform(-p["jitter_ms"], p["jitter_ms"])) / 1000)
        with self.cv:
            heapq.heappush(self.queue, (time.time() + delay, next(self.counter), out_topic, data))
            self.cv.notify()

    def _corrupt(self, data):
        i = self.rng.randrange(len(data))
        choices = string.ascii_letters + string.digits
        new = self.rng.choice([c for c in choices if c != data[i]])
        return data[:i] + new + data[i + 1:]

    def _deliver_loop(self):
        while self.running:
            with self.cv:
                while self.running and (not self.queue or self.queue[0][0] > time.time()):
                    wait = None if not self.queue else max(0.0, self.queue[0][0] - time.time())
                    self.cv.wait(wait)
                if not self.running:
                    return
                _, _, topic, data = heapq.heappop(self.queue)
            self.bus.publish(topic, data)
            self.stats["forwarded"] += 1

    def _report(self):
        self.bus.publish(Topics.SIM_CHANNEL_STATE, {"preset": self.preset, **self.params, **self.stats},
                         retain=True)

    def _report_loop(self):
        while self.running:
            self._report()
            time.sleep(1.0)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Simulated RF channel")
    ap.add_argument("--host"); ap.add_argument("--port", type=int)
    a = ap.parse_args()
    RFChannel(a.host, a.port).start()
    print("RF channel running. Ctrl+C to stop.")
    while True:
        time.sleep(1)
