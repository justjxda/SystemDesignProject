"""Live, human-readable log of what the backend is doing, printed in the run_system window.
It only listens (never sends), so it cannot change how the system behaves."""
import time
from datetime import datetime

from . import protocol as P
from .bus import Bus, loads
from .config import Topics

WATCH_FIELDS = {"t1": ["mission_state"], "t2": ["nav_mode", "route"], "t4": ["fault"], "t5": ["payload_kg"]}
TEAM_NAMES = {"t1": "TEAM 1 MISSION", "t2": "TEAM 2 AUTONOMY", "t4": "TEAM 4 POWER", "t5": "TEAM 5 PAYLOAD"}


def _p(tag, text):
    print(f"{datetime.now():%H:%M:%S.%f}"[:-3] + f"  {tag:<22} {text}", flush=True)


class BackendLog:
    def __init__(self, host=None, port=None):
        self.bus = Bus("backend-log", host, port)
        self.last_status = {}
        self.events_seen = set()

    def start(self):
        s = self.bus.subscribe
        s(Topics.OPS_CMD, self._ops_cmd)
        s(Topics.RF_UP_TX, lambda t, p: self._frame("GROUND RADIO -> AIR", p))
        s(Topics.RF_UP_RX, lambda t, p: self._frame("AIR -> VEHICLE RADIO", p))
        s(Topics.RF_DOWN_RX, lambda t, p: self._frame("AIR -> GROUND RADIO", p))
        s(Topics.COMMS_EVENTS, self._event)
        s(Topics.CAN_CMD, self._can_cmd)
        s(Topics.OPS_ACK, self._ack)
        s(Topics.CAN_STATUS_ALL, self._status)
        s(Topics.SIM_CHANNEL_SET, lambda t, p: _p("RF CHANNEL", f"conditions set to {loads(p)}"))
        s(Topics.SIM_FAULT, lambda t, p: _p("FAULT INJECTED", str(loads(p))))
        s(Topics.OPS_EVENTS, self._ops_event)
        s(Topics.CAN_EVENT_ACK.format(team="+"), self._event_ack)
        self.bus.start()
        _p("BACKEND", "live log started (heartbeats and routine telemetry hidden)")
        return self

    def _ops_cmd(self, t, p):
        m = loads(p) or {}
        params = f" {m['params']}" if m.get("params") else ""
        _p("OPERATOR -> GROUND", f"{m.get('cmd')}{params} from {m.get('op_id')}")

    def _frame(self, tag, raw):
        try:
            body = P.decode(raw)
        except P.InvalidFrame:
            return                                  # the vehicle radio logs the rejection itself
        if body["type"] not in ("CMD", "ACK", "NACK", "SYNC", "EVT", "EVT_ACK"):
            return                                  # skip 10 Hz heartbeats and telemetry
        crc = (loads(raw) or {}).get("crc")
        p = body["payload"]
        detail = p.get("cmd") or (f"{p.get('team')} event {p.get('event_id', (p.get('event') or {}).get('event_id'))}"
                                  if body["type"] in ("EVT", "EVT_ACK") else None)
        what = " ".join(x for x in (body["type"], detail) if x)
        _p(tag, f"{what} frame seq={body['seq']} crc={crc}")

    def _event(self, t, p):
        e = loads(p) or {}
        kind, src = e.get("event"), e.get("src", "").upper()
        if kind == "LINK_STATE":
            m = e.get("metrics", {})
            _p(f"{src} LINK", f"{e['old']} -> {e['new']}  (loss {m.get('loss_pct')}%, "
                              f"latency {m.get('latency_ms')} ms)")
        elif kind == "FRAME_REJECTED":
            _p(f"{src} RADIO", f"REJECTED frame: {e.get('reason')} (corrupted in transit)")
        elif kind in ("CMD_REJECTED_AT_GROUND", "CMD_REJECTED_AT_VEHICLE"):
            _p(f"{src} RADIO", f"REJECTED {e.get('cmd')}: {e.get('reason')}")
        elif kind == "CMD_RETRY":
            _p("GROUND RADIO", f"no ACK yet, resending (attempt {e.get('attempt')})")
        elif kind == "CMD_TIMEOUT":
            _p("GROUND RADIO", "gave up: no ACK after all retries")
        elif kind == "DUPLICATE_CMD":
            _p("VEHICLE RADIO", "duplicate (retry) received: re-sent ACK, NOT executed twice")
        elif kind == "DUPLICATE_EVENT":
            _p("GROUND RADIO", f"repeat of {e.get('team')} event {e.get('event_id')}: confirmed again, not shown twice")
        elif kind == "EVENT_UNCONFIRMED":
            _p("VEHICLE RADIO", f"{e.get('team')} event {e.get('event_id')} not confirmed yet; team will resend")
        elif kind in ("EVENT_REJECTED", "EVENT_OVERSIZE"):
            _p("VEHICLE RADIO", f"{kind.replace('_', ' ').lower()} from {e.get('team')}: {e.get('reason', e.get('size'))}")

    def _ops_event(self, t, p):
        m = loads(p) or {}
        ev = {k: v for k, v in (m.get("event") or {}).items() if k not in ("type", "ts")}
        _p("GROUND -> OPERATOR", f"{m.get('team')} EVENT {ev}")

    def _event_ack(self, t, p):
        m = loads(p) or {}
        _p(f"VEHICLE RADIO -> {t.rsplit('/', 1)[-1].upper()}", f"event {m.get('event_id')} {m.get('status')}")

    def _can_cmd(self, t, p):
        m = loads(p) or {}
        params = f" {m['params']}" if m.get("params") else ""
        _p("VEHICLE RADIO -> CAN", f"validated {m.get('cmd')}{params} delivered to vehicle")

    def _ack(self, t, p):
        m = loads(p) or {}
        if m.get("status") == "SENT":
            return
        extra = f" round trip {m['rtt_ms']} ms" if m.get("rtt_ms") is not None else ""
        reason = f" ({m['reason']})" if m.get("reason") else ""
        _p("GROUND -> OPERATOR", f"{m.get('status')} for {m.get('cmd')}{extra}{reason}")

    def _status(self, t, p):
        team = t.rsplit("/", 1)[-1]
        m = loads(p) or {}
        if m.get("type") == "event":
            key = (team, m.get("event_id"))
            if key in self.events_seen:
                _p(f"{TEAM_NAMES.get(team, team)}", f"resent event {m.get('event_id')} (no confirmation yet)")
            else:
                self.events_seen.add(key)
                _p(f"{TEAM_NAMES.get(team, team)}", f"raised event {m.get('event_id')}: "
                   f"{ {k: v for k, v in m.items() if k not in ('type', 'event_id', 'ts')} }")
            return
        for field in WATCH_FIELDS.get(team, []):
            old = self.last_status.get((team, field), "<unset>")
            if m.get(field) != old:
                self.last_status[(team, field)] = m.get(field)
                if old != "<unset>":
                    _p(TEAM_NAMES[team], f"{field}: {old} -> {m.get(field)}")
