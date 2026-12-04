"""Team 3 ground-side radio (operator station end of the link).

In:  aegis/ops/cmd        operator commands from Team 5        (INT-COM-01)
     rf/down/rx           frames from the vehicle              (INT-COM-03)
Out: rf/up/tx             framed + CRC'd commands, heartbeats  (INT-COM-02)
     aegis/ops/ack        ACK / NACK / TIMEOUT / EXPIRED / REJECTED per command (COM-002)
     aegis/ops/telemetry  vehicle status for the operator screen (COM-003, COM-007)
     aegis/ops/link_state NORMAL / DEGRADED / LOST / RECOVERING + metrics (COM-004/005/006)
     aegis/ops/events     each team event, once (repeats are confirmed again but not re-shown)
"""
import time

from . import config as C
from . import protocol as P
from .bus import loads
from .commands import FROM_SOURCE_NAME
from .config import Topics
from .link_monitor import LinkState
from .radio_base import RadioBase


class GroundRadio(RadioBase):
    NAME = "ground"
    TX_TOPIC, RX_TOPIC = Topics.RF_UP_TX, Topics.RF_DOWN_RX

    def __init__(self, host=None, port=None):
        super().__init__(host, port)
        self.pending = {}            # msg_id -> dict(body, sent_at, tries, op_id)
        self.last_telemetry = None
        self.last_telemetry_at = None
        self.last_state_pub = 0.0
        self.seen_events = {}        # (team, event_id) -> time first received

    def setup_subscriptions(self):
        self.bus.subscribe(Topics.OPS_CMD, self._on_operator_cmd)

    # ---- operator side ---------------------------------------------------
    def _on_operator_cmd(self, topic, payload):
        req = loads(payload) or {}
        ref = req.get("ref")                     # operator's own id so they can match the ack
        # Accept a team's own command names too, e.g. "cmd.ack_fault" -> "ACK_FAULT" (aegis/commands.py)
        if isinstance(req.get("cmd"), str):
            req["cmd"] = FROM_SOURCE_NAME.get(req["cmd"], req["cmd"])
        reject = self._authorize(req)
        if reject:
            self._ack(ref, "REJECTED", req.get("cmd"), reason=reject)
            self.event("CMD_REJECTED_AT_GROUND", cmd=req.get("cmd"), reason=reject)
            return
        if self.monitor.state == LinkState.LOST:
            # Never queue commands during LOST: they would arrive stale after recovery (COM-007).
            self._ack(ref, "NOT_SENT", req["cmd"], reason="link LOST")
            return
        prio = C.COMMANDS[req["cmd"]]
        body = P.make_body("CMD", self.NAME, "vehicle", next(self.seq),
                           {"cmd": req["cmd"], "params": req.get("params", {}),
                            "op_id": req["op_id"], "ref": ref}, prio)
        with self.lock:   # register before transmitting so a fast ACK always finds its entry
            self.pending[body["msg_id"]] = {"body": body, "sent_at": time.time(), "first_sent": time.time(),
                                            "tries": 1, "ref": ref, "prio": prio}
        self.tx.push(prio, P.encode(body), "CMD")
        self._ack(ref, "SENT", req["cmd"], msg_id=body["msg_id"])

    @staticmethod
    def _authorize(req):
        cmd, op, token = req.get("cmd"), req.get("op_id"), req.get("token")
        if cmd not in C.COMMANDS:
            return f"unknown command {cmd!r}"
        if C.AUTHORIZED_OPERATORS.get(op) != token or token is None:
            return "operator not authorized"
        return None

    def _ack(self, ref, status, cmd, **extra):
        self.bus.publish(Topics.OPS_ACK, {"t": time.time(), "ref": ref, "cmd": cmd, "status": status, **extra})

    # ---- vehicle side ----------------------------------------------------
    def handle_frame(self, body):
        p = body["payload"]
        if body["type"] in ("ACK", "NACK"):
            with self.lock:
                entry = self.pending.pop(p.get("ack_of"), None)
            if entry is None:
                return                              # duplicate ack for a retried command
            rtt = round((time.time() - entry["first_sent"]) * 1000, 1)
            status = "ACK" if body["type"] == "ACK" else "NACK"
            self._ack(entry["ref"], status, p.get("cmd"), msg_id=p.get("ack_of"), rtt_ms=rtt,
                      tries=entry["tries"], reason=p.get("reason"))
        elif body["type"] in ("TLM", "SYNC"):
            self.last_telemetry, self.last_telemetry_at = p, body["ts"]
            self.bus.publish(Topics.OPS_TELEMETRY, {"t": time.time(), "vehicle_ts": body["ts"],
                                                    "sync": body["type"] == "SYNC",
                                                    "link_state": self.monitor.state.value, "status": p})
        elif body["type"] == "EVT":
            team, ev = p.get("team"), p.get("event") or {}
            key = (team, ev.get("event_id"))
            with self.lock:
                first = key not in self.seen_events
                if first:
                    self.seen_events[key] = time.time()
            if first:
                self.bus.publish(Topics.OPS_EVENTS, {"t": time.time(), "team": team, "event": ev,
                                                     "link_state": self.monitor.state.value})
            else:
                self.event("DUPLICATE_EVENT", team=team, event_id=key[1])
            # Always confirm, so a repeat whose earlier confirmation was lost still gets one.
            self.send("EVT_ACK", {"team": team, "event_id": key[1]}, prio=C.PRIO_ACK, dst="vehicle")

    # ---- 10 Hz tick ------------------------------------------------------
    def tick(self, now):
        slack = 0.5 / C.HEARTBEAT_HZ          # half a tick, same reason as DR-001
        with self.lock:
            for k in [k for k, t in self.seen_events.items() if now - t > 600]:
                del self.seen_events[k]      # event IDs only count up, so 10 minutes of memory is plenty
        with self.lock:
            for msg_id, e in list(self.pending.items()):
                age = now - e["first_sent"]
                if age >= C.TIMEOUT_REPORT_S:
                    del self.pending[msg_id]
                    self._ack(e["ref"], "TIMEOUT", e["body"]["payload"]["cmd"], msg_id=msg_id, tries=e["tries"])
                    self.event("CMD_TIMEOUT", msg_id=msg_id)
                    continue
                # No new copies after RESEND_STOP_S: they would reach the vehicle too old (DR-007).
                if age > C.RESEND_STOP_S + slack or now - e["sent_at"] < C.RESEND_INTERVAL_S - slack:
                    continue
                # Retransmit the SAME frame (same msg_id) so the vehicle can de-duplicate.
                self.tx.push(e["prio"], P.encode(e["body"]), "CMD")
                e["sent_at"], e["tries"] = now, e["tries"] + 1
                self.event("CMD_RETRY", msg_id=msg_id, attempt=e["tries"])
        if now - self.last_state_pub >= 0.5:
            self._publish_state(now)

    def _publish_state(self, now):
        self.last_state_pub = now
        self.bus.publish(Topics.OPS_LINK_STATE, {
            "t": now, "state": self.monitor.state.value, **self.monitor.metrics,
            "last_status_at": self.last_telemetry_at,
            "pending_commands": len(self.pending),
        }, retain=True)

    def on_state_change(self, old, new, now):
        if new == LinkState.LOST:
            with self.lock:
                expired, self.pending = self.pending, {}
            for msg_id, e in expired.items():
                self._ack(e["ref"], "EXPIRED", e["body"]["payload"]["cmd"], msg_id=msg_id, reason="link LOST")
        self._publish_state(now)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Team 3 ground radio")
    ap.add_argument("--host"); ap.add_argument("--port", type=int)
    a = ap.parse_args()
    GroundRadio(a.host, a.port).start()
    print("Ground radio running. Ctrl+C to stop.")
    while True:
        time.sleep(1)
