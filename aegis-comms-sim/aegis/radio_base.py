"""Shared pieces of the ground and vehicle radios: priority transmit queue, heartbeat,
link monitor wiring and the 10 Hz tick loop."""
import heapq
import itertools
import threading
import time

from . import config as C
from . import protocol as P
from .bus import Bus
from .config import Topics
from .link_monitor import LinkMonitor, LinkState


class TxQueue:
    """Command prioritization (ICD design decision 1): lower prio number goes first; when the
    link is degraded only a few frames fit per tick, so telemetry waits behind commands."""

    def __init__(self):
        self.heap, self.counter, self.lock = [], itertools.count(), threading.Lock()

    def push(self, prio, raw, kind):
        with self.lock:
            heapq.heappush(self.heap, (prio, next(self.counter), raw, kind))

    def drain(self, limit):
        with self.lock:
            out = [heapq.heappop(self.heap) for _ in range(min(limit, len(self.heap)))]
        return out

    def drop_kind(self, kind):
        with self.lock:
            self.heap = [x for x in self.heap if x[3] != kind]
            heapq.heapify(self.heap)

    def __len__(self):
        return len(self.heap)


class RadioBase:
    NAME = "radio"
    TX_TOPIC = RX_TOPIC = None

    def __init__(self, host=None, port=None):
        self.bus = Bus(self.NAME, host, port)
        self.monitor = LinkMonitor(on_change=self._state_changed)
        self.tx = TxQueue()
        self.seq = itertools.count()
        self.running = False
        self.lock = threading.RLock()

    # ---- lifecycle ---------------------------------------------------
    def start(self):
        self.bus.subscribe(self.RX_TOPIC, self._on_rf)
        self.setup_subscriptions()
        self.bus.start()
        self.running = True
        threading.Thread(target=self._loop, daemon=True, name=self.NAME).start()
        return self

    def stop(self):
        self.running = False
        self.bus.stop()

    # ---- sending -----------------------------------------------------
    def send(self, ftype, payload=None, prio=2, msg_id=None, dst="any"):
        body = P.make_body(ftype, self.NAME, dst, next(self.seq), payload, prio, msg_id)
        self.tx.push(prio, P.encode(body), ftype)
        return body

    def event(self, kind, **info):
        self.bus.publish(Topics.COMMS_EVENTS, {"t": time.time(), "src": self.NAME, "event": kind, **info})

    # ---- receiving ---------------------------------------------------
    def _on_rf(self, topic, payload):
        now = time.time()
        try:
            body = P.decode(payload)
        except P.InvalidFrame as e:
            with self.lock:
                self.monitor.invalid_received()
            self.event("FRAME_REJECTED", reason=str(e))
            return
        with self.lock:
            self.monitor.frame_received(now, body["ts"], body["type"] == "HB")
        if body["type"] != "HB":
            self.handle_frame(body)

    # ---- main loop ---------------------------------------------------
    def _loop(self):
        period = 1.0 / C.HEARTBEAT_HZ
        next_t = time.time()
        while self.running:
            now = time.time()
            with self.lock:
                self.monitor.evaluate(now)
            self.send("HB", prio=C.PRIO_HEARTBEAT)
            self.tick(now)
            limit = (C.TX_FRAMES_PER_TICK_DEGRADED if self.monitor.state == LinkState.DEGRADED
                     else C.TX_FRAMES_PER_TICK_NORMAL)
            for _, _, raw, _ in self.tx.drain(limit):
                self.bus.publish(self.TX_TOPIC, raw)
            if self.monitor.state == LinkState.DEGRADED:
                self.tx.drop_kind("HB")      # stale heartbeats are worthless; don't let them pile up
            next_t += period
            time.sleep(max(0.0, next_t - time.time()))

    def _state_changed(self, old, new, now):
        self.event("LINK_STATE", old=old.value, new=new.value, metrics=self.monitor.metrics)
        self.on_state_change(old, new, now)

    # ---- hooks for subclasses -----------------------------------------
    def setup_subscriptions(self): ...
    def handle_frame(self, body): ...
    def tick(self, now): ...
    def on_state_change(self, old, new, now): ...
