"""Signal-loss state machine (COM-004/005/006/007). Pure logic, no MQTT, so it can be
unit-tested with a fake clock. Both radios (ground and vehicle) run one of these."""
from collections import deque
from enum import Enum

from . import config as C


class LinkState(str, Enum):
    NORMAL = "NORMAL"
    DEGRADED = "DEGRADED"
    LOST = "LOST"
    RECOVERING = "RECOVERING"


class LinkMonitor:
    def __init__(self, on_change=None, hb_hz=C.HEARTBEAT_HZ):
        # Fail-safe default: no link until we have heard the other side.
        self.state = LinkState.LOST
        self.on_change = on_change
        self.hb_hz = hb_hz
        self.samples = deque()          # (rx_time, latency_s) for heartbeats
        self.last_rx = None
        self.recover_start = None
        self.pending_state = None
        self.pending_since = None
        self.invalid_frames = 0
        self.metrics = {"loss_pct": 100.0, "latency_ms": None, "silence_s": None}

    # ---- inputs -------------------------------------------------------
    def frame_received(self, now, sent_ts, is_heartbeat):
        if self.last_rx is not None and now - self.last_rx > C.RECOVER_MAX_GAP_S:
            self.recover_start = now     # gap -> restart the continuous-recovery clock
        if self.recover_start is None:
            self.recover_start = now
        self.last_rx = now
        if is_heartbeat:
            self.samples.append((now, max(0.0, now - sent_ts)))

    def invalid_received(self):
        self.invalid_frames += 1

    # ---- evaluation (call ~10 Hz) -------------------------------------
    def evaluate(self, now):
        while self.samples and now - self.samples[0][0] > C.METRIC_WINDOW_S:
            self.samples.popleft()
        expected = self.hb_hz * C.METRIC_WINDOW_S
        loss = max(0.0, 1.0 - len(self.samples) / expected)
        latency = sum(s[1] for s in self.samples) / len(self.samples) if self.samples else None
        silence = None if self.last_rx is None else now - self.last_rx
        self.metrics = {
            "loss_pct": round(loss * 100, 1),
            "latency_ms": None if latency is None else round(latency * 1000, 1),
            "silence_s": None if silence is None else round(silence, 2),
            "invalid_frames": self.invalid_frames,
        }
        quality_ok = loss <= C.NORMAL_MAX_LOSS and (latency is None or latency <= C.NORMAL_MAX_LATENCY_S)

        if silence is None or silence > C.LOST_TIMEOUT_S:
            self.recover_start = None
            return self._set(LinkState.LOST, now)
        if silence > C.RECOVER_MAX_GAP_S:
            self.recover_start = None
        if self.state == LinkState.LOST:
            return self._set(LinkState.RECOVERING, now)
        if self.state == LinkState.RECOVERING:
            if self.recover_start is not None and now - self.recover_start >= C.RECOVER_HOLD_S:
                return self._set(LinkState.NORMAL if quality_ok else LinkState.DEGRADED, now)
            return self.state
        # NORMAL <-> DEGRADED with debounce
        target = LinkState.NORMAL if quality_ok else LinkState.DEGRADED
        if target == self.state:
            self.pending_state = None
            return self.state
        if self.pending_state != target:
            self.pending_state, self.pending_since = target, now
        if now - self.pending_since >= C.STATE_DEBOUNCE_S:
            return self._set(target, now)
        return self.state

    def _set(self, new, now):
        if new != self.state:
            old, self.state = self.state, new
            self.pending_state = None
            if self.on_change:
                self.on_change(old, new, now)
        return self.state
