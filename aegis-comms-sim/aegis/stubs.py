"""STAND-INS for the other teams' vehicle software. Team 3 does not own any of this.
Each class only exists so our comms can be tested end to end before the real team code is
ready. When Team 1/2/4/5 have their own program, they publish to the same topics and you
simply stop running the matching stub (run_system.py --no-stub t2, for example).

Contract each team must honour (see docs/TOPICS.md):
  publish  vehicle/can/status/<t1|t2|t4|t5>  JSON status, ~5 Hz
  listen   vehicle/can/cmd                   commands already validated by Team 3
  Team 2 also listens to vehicle/can/link_state for the lost_flag (INT-COM-05)
  Events: publish {"type": "event", "event_id": n, "ts": ...} on the same status topic, keep it
  until vehicle/can/event_ack/<team> confirms that event_id, resend it after 5 s if not (INT-COM-08)
"""
import itertools
import threading
import time

from . import config as C
from .bus import Bus, loads
from .config import Topics


class Stub:
    TEAM = "tX"
    HZ = 5

    def __init__(self, host=None, port=None):
        self.bus = Bus(f"stub-{self.TEAM}", host, port)
        self.running = False
        self.event_ids = itertools.count(1)
        self.unconfirmed = {}            # event_id -> [event, time last sent]
        self.ev_lock = threading.Lock()

    def start(self):
        self.bus.subscribe(Topics.CAN_CMD, lambda t, p: self.on_cmd(loads(p) or {}))
        self.bus.subscribe(Topics.SIM_FAULT, lambda t, p: self._fault(loads(p) or {}))
        self.bus.subscribe(Topics.CAN_EVENT_ACK.format(team=self.TEAM), self._event_ack)
        self.subscriptions()
        self.bus.start()
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()
        return self

    def stop(self):
        self.running = False
        self.bus.stop()

    def _loop(self):
        while self.running:
            self.step(1.0 / self.HZ)
            self.bus.publish(Topics.CAN_STATUS.format(team=self.TEAM), self.status())
            self._resend_events()
            time.sleep(1.0 / self.HZ)

    # ---- events: what the sending team described to us -----------------------
    def send_event(self, **fields):
        ev = {"type": "event", "event_id": next(self.event_ids), "ts": time.time(), **fields}
        with self.ev_lock:
            self.unconfirmed[ev["event_id"]] = [ev, time.time()]
        self.bus.publish(Topics.CAN_STATUS.format(team=self.TEAM), ev)

    def _event_ack(self, topic, payload):
        ack = loads(payload) or {}
        if ack.get("status") == "DELIVERED":
            with self.ev_lock:
                self.unconfirmed.pop(ack.get("event_id"), None)

    def _resend_events(self):
        now = time.time()
        with self.ev_lock:
            due = [rec for rec in self.unconfirmed.values() if now - rec[1] >= C.TEAM_EVENT_RESEND_S]
            for rec in due:
                rec[1] = now
        for ev, _ in due:
            self.bus.publish(Topics.CAN_STATUS.format(team=self.TEAM), ev)

    def _fault(self, msg):
        if msg.get("team") == self.TEAM:
            self.on_fault(msg.get("fault"))

    def subscriptions(self): ...
    def on_cmd(self, cmd): ...
    def on_fault(self, fault): ...
    def step(self, dt): ...
    def status(self): return {}


class Team1Mission(Stub):
    TEAM = "t1"

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.mission_id, self.state, self.destination, self.progress = None, "IDLE", None, 0.0

    def subscriptions(self):
        self.bus.subscribe(Topics.CAN_STATUS.format(team="t2"), self._nav)

    def _nav(self, t, p):
        nav = loads(p) or {}
        self.progress = nav.get("progress_pct", self.progress)
        if self.state == "EN_ROUTE" and self.progress >= 100:
            self.state = "DELIVERED"

    def on_cmd(self, c):
        if c.get("cmd") in ("START_MISSION", "NEW_MISSION"):
            self.mission_id = c["params"].get("mission_id", "M-1")
            self.destination = c["params"].get("destination", "OBJ-1")
            self.state = "EN_ROUTE"
        elif c.get("cmd") == "ABORT_MISSION":
            self.state = "ABORTED"

    def status(self):
        return {"mission_id": self.mission_id, "mission_state": self.state, "destination": self.destination}


class Team2Autonomy(Stub):
    TEAM = "t2"
    SPEED_PCT_PER_S = 2.0

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.mode, self.route, self.progress, self.resume_mode = "IDLE", "PRIMARY", 0.0, None

    def subscriptions(self):
        self.bus.subscribe(Topics.CAN_LINK_STATE, self._link)

    def _link(self, t, p):
        msg = loads(p) or {}
        if msg.get("lost_flag") and self.mode != "LOST_COMMS_SAFE_STOP":
            # ASSUMPTION until Teams 1 & 2 approve: lost-comms behaviour = controlled safe stop,
            # then resume the previous mode once the link is back to NORMAL.
            self.resume_mode, self.mode = self.mode, "LOST_COMMS_SAFE_STOP"
        elif self.mode == "LOST_COMMS_SAFE_STOP" and msg.get("state") == "NORMAL":
            self.mode, self.resume_mode = self.resume_mode or "IDLE", None

    def on_cmd(self, c):
        cmd = c.get("cmd")
        if cmd in ("START_MISSION", "NEW_MISSION"):
            self.mode, self.progress = "DRIVING", 0.0 if cmd == "NEW_MISSION" else self.progress
        elif cmd == "REROUTE":
            self.route = c["params"].get("route", "ALTERNATE")
        elif cmd in ("EMERGENCY_STOP", "PAUSE"):
            self.mode = "STOPPED" if cmd == "EMERGENCY_STOP" else "PAUSED"
        elif cmd == "RESUME" and self.mode in ("PAUSED", "STOPPED"):
            self.mode = "DRIVING"
        elif cmd == "ABORT_MISSION":
            self.mode = "STOPPED"

    def on_fault(self, fault):
        if fault == "ROUTE_BLOCKED":
            self.mode = "BLOCKED_AWAITING_ROUTE"

    def step(self, dt):
        if self.mode == "BLOCKED_AWAITING_ROUTE" and self.route != "PRIMARY":
            self.mode = "DRIVING"
        if self.mode == "DRIVING":
            self.progress = min(100.0, self.progress + self.SPEED_PCT_PER_S * dt)
            if self.progress >= 100:
                self.mode = "ARRIVED"

    def status(self):
        return {"nav_mode": self.mode, "route": self.route, "progress_pct": round(self.progress, 1)}


class Team4Power(Stub):
    TEAM = "t4"

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.battery, self.fault, self.driving = 100.0, None, False

    def subscriptions(self):
        self.bus.subscribe(Topics.CAN_STATUS.format(team="t2"),
                           lambda t, p: setattr(self, "driving", (loads(p) or {}).get("nav_mode") == "DRIVING"))

    def on_fault(self, fault):
        self.fault = fault
        if fault:
            self.send_event(kind="FAULT", fault=fault, battery_pct=round(self.battery, 1))

    def step(self, dt):
        self.battery = max(0.0, self.battery - (0.3 if self.driving else 0.02) * dt)

    def status(self):
        volts = 0.0 if self.fault == "BUS_UNDERVOLT" else 24.0 * (0.85 + 0.15 * self.battery / 100)
        return {"battery_pct": round(self.battery, 1), "bus_voltage": round(volts, 2), "fault": self.fault}


class Team5Payload(Stub):
    TEAM = "t5"

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.kg = 20.0

    def on_cmd(self, c):
        # No weight limit: any authorized, intact SET_PAYLOAD is applied as sent.
        if c.get("cmd") == "SET_PAYLOAD":
            self.kg = float(c["params"].get("kg", self.kg))

    def status(self):
        return {"payload_kg": self.kg}


ALL_STUBS = {"t1": Team1Mission, "t2": Team2Autonomy, "t4": Team4Power, "t5": Team5Payload}
