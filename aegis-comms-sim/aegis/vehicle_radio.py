"""Team 3 vehicle-side radio + CAN gateway.

In:  rf/up/rx                  frames from the ground station
     vehicle/can/status/<team> status from Teams 1, 2, 4, 5 on the vehicle (INT-COM-04)
Out: rf/down/tx                heartbeats, ACK/NACK, telemetry, recovery SYNC
     vehicle/can/cmd           commands that passed validation (only these reach the vehicle)
     vehicle/can/link_state    lost-link flag for Team 2 autonomy (INT-COM-05)
     vehicle/can/event_ack/<team>  confirmation for each team event (INT-COM-08)

Team events: a message on vehicle/can/status/<team> with "type": "event" is not status. It is
sent to the ground as its own EVT frame (resent every 0.5 s for up to 3.5 s) and confirmed back to
the team when the ground station replies. Teams resend unconfirmed events after 5 s themselves.
"""
import time

from . import config as C
from . import protocol as P
from .bus import loads
from .config import Topics
from .link_monitor import LinkState
from .radio_base import RadioBase


class VehicleRadio(RadioBase):
    NAME = "vehicle"
    TX_TOPIC, RX_TOPIC = Topics.RF_DOWN_TX, Topics.RF_UP_RX

    def __init__(self, host=None, port=None):
        super().__init__(host, port)
        self.status = {}                 # team -> latest status dict
        self.seen = {}                   # msg_id -> (time, ack payload) for duplicate handling
        self.last_tlm = 0.0
        self.last_sync = 0.0
        self.last_flag_pub = 0.0
        self.pending_events = {}         # (team, event_id) -> {"raw", "first_sent", "sent_at"}

    def setup_subscriptions(self):
        self.bus.subscribe(Topics.CAN_STATUS_ALL, self._on_status)

    def _on_status(self, topic, payload):
        msg = loads(payload)
        if not isinstance(msg, dict):
            return
        team = topic.rsplit("/", 1)[-1]
        if msg.get("type") == "event":
            self._forward_event(team, msg, len(payload))
        else:
            self.status[team] = msg          # status: newest replaces the last

    # ---- team events (INT-COM-04 up, INT-COM-08 confirmation) --------------
    def _forward_event(self, team, msg, size):
        eid = msg.get("event_id")
        if not isinstance(eid, int) or isinstance(eid, bool):
            self.event("EVENT_REJECTED", team=team, reason="event_id must be a whole number")
            return
        if size > C.EVENT_MAX_BYTES:
            self.event("EVENT_OVERSIZE", team=team, event_id=eid, size=size)   # forwarded anyway
        key = (team, eid)
        with self.lock:
            if key in self.pending_events:
                return                       # already being sent; our own resends cover it
            body = P.make_body("EVT", self.NAME, "ground", next(self.seq),
                               {"team": team, "event": msg}, C.PRIO_EVENT)
            raw = P.encode(body)
            now = time.time()
            self.pending_events[key] = {"raw": raw, "first_sent": now, "sent_at": now}
        self.tx.push(C.PRIO_EVENT, raw, "EVT")

    def _event_confirmed(self, p):
        team, eid = p.get("team"), p.get("event_id")
        with self.lock:
            self.pending_events.pop((team, eid), None)
        # Confirm even if we had already stopped resending: the team may have resent it itself.
        self.bus.publish(Topics.CAN_EVENT_ACK.format(team=team),
                         {"event_id": eid, "status": "DELIVERED", "ts": time.time()})

    # ---- command validation (COM-008, COM-006/007) -------------------------
    def validate_command(self, body, now):
        p = body["payload"]
        if C.AUTHORIZED_OPERATORS.get(p.get("op_id")) is None:
            return "unauthorized operator"
        if p.get("cmd") not in C.COMMANDS:
            return "unknown command"
        if now - body["ts"] > C.MAX_COMMAND_AGE_S:
            return "stale command"
        if self.monitor.state == LinkState.LOST:
            return "link LOST"
        return None

    def handle_frame(self, body):
        if body["type"] == "EVT_ACK":
            self._event_confirmed(body["payload"])
            return
        if body["type"] != "CMD":
            return
        now = time.time()
        msg_id, p = body["msg_id"], body["payload"]
        if msg_id in self.seen:          # retry of a command we already handled: re-ack, don't re-execute
            ftype, ack = self.seen[msg_id][1]
            self.send(ftype, ack, prio=C.PRIO_ACK, dst="ground")
            self.event("DUPLICATE_CMD", msg_id=msg_id)
            return
        reason = self.validate_command(body, now)
        if reason:
            ack = {"ack_of": msg_id, "cmd": p.get("cmd"), "reason": reason}
            self.seen[msg_id] = (now, ("NACK", ack))
            self.send("NACK", ack, prio=C.PRIO_ACK, dst="ground")
            self.event("CMD_REJECTED_AT_VEHICLE", msg_id=msg_id, cmd=p.get("cmd"), reason=reason)
            return
        self.bus.publish(Topics.CAN_CMD, {"t": now, "msg_id": msg_id, "cmd": p["cmd"],
                                          "params": p.get("params", {}), "op_id": p["op_id"]})
        ack = {"ack_of": msg_id, "cmd": p["cmd"]}
        self.seen[msg_id] = (now, ("ACK", ack))
        self.send("ACK", ack, prio=C.PRIO_ACK, dst="ground")
        self.event("CMD_EXECUTED", msg_id=msg_id, cmd=p["cmd"])

    # ---- 10 Hz tick --------------------------------------------------------
    def tick(self, now):
        state = self.monitor.state
        # Half-tick tolerance: the loop runs every 0.1 s with jitter, so "0.2 s elapsed" may read 0.199 s.
        slack = 0.5 / C.HEARTBEAT_HZ
        if state == LinkState.NORMAL and now - self.last_tlm >= 1.0 / C.TELEMETRY_HZ_NORMAL - slack:
            self._send_status("TLM", now)
        elif state == LinkState.DEGRADED and now - self.last_tlm >= 1.0 / C.TELEMETRY_HZ_DEGRADED - slack:
            self._send_status("TLM", now)
        elif state == LinkState.RECOVERING and now - self.last_sync >= 1.0:
            self.last_sync = now
            self._send_status("SYNC", now)       # COM-007: push full current status on recovery
        if now - self.last_flag_pub >= 0.5:
            self._publish_flag(now)
        for k in [k for k, (t, _) in self.seen.items() if now - t > 60]:
            del self.seen[k]
        self._resend_events(now, slack)

    def _resend_events(self, now, slack):
        """Same timing rule as commands: a copy every 0.5 s, none after 3.5 s."""
        with self.lock:
            for key, e in list(self.pending_events.items()):
                if now - e["first_sent"] > C.RESEND_STOP_S + slack:
                    del self.pending_events[key]          # the team resends it after 5 s
                    self.event("EVENT_UNCONFIRMED", team=key[0], event_id=key[1])
                elif now - e["sent_at"] >= C.RESEND_INTERVAL_S - slack:
                    e["sent_at"] = now
                    self.tx.push(C.PRIO_EVENT, e["raw"], "EVT")

    def _send_status(self, ftype, now):
        self.last_tlm = now
        self.send(ftype, {"teams": self.status, "link": self.monitor.state.value},
                  prio=C.PRIO_ACK if ftype == "SYNC" else C.PRIO_TELEMETRY, dst="ground")

    def _publish_flag(self, now):
        self.last_flag_pub = now
        self.bus.publish(Topics.CAN_LINK_STATE, {"t": now, "state": self.monitor.state.value,
                                                 "lost_flag": self.monitor.state == LinkState.LOST},
                         retain=True)

    def on_state_change(self, old, new, now):
        self._publish_flag(now)                  # INT-COM-05: tell Team 2 immediately (< 10 ms)
        if new == LinkState.RECOVERING:
            self.last_sync = 0.0
        if new == LinkState.DEGRADED:
            self.tx.drop_kind("TLM")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Team 3 vehicle radio")
    ap.add_argument("--host"); ap.add_argument("--port", type=int)
    a = ap.parse_args()
    VehicleRadio(a.host, a.port).start()
    print("Vehicle radio running. Ctrl+C to stop.")
    while True:
        time.sleep(1)
