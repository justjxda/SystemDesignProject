"""Automated Operation IRON HAWK run for Team 3. Starts the system, plays the operator,
breaks the link on purpose, and checks COM-001..COM-008. Writes test evidence to
evidence/<timestamp>/ (events.jsonl = every message on the bus, report.md = pass/fail).

    python scenario_iron_hawk.py --embedded-broker
"""
import argparse
import json
import os
import sys
import threading
import time
from datetime import datetime

from aegis import protocol as P
from aegis.bus import Bus, loads
from aegis.config import Topics
from aegis.stubs import Team2Autonomy
import run_system

OP, TOKEN = "OP-ALPHA", "alpha-demo-token"


class Recorder:
    def __init__(self, host, port):
        self.events, self.lock = [], threading.Lock()
        self.bus = Bus("recorder", host, port)
        self.bus.subscribe("#", self._rec)

    def _rec(self, topic, payload):
        data = loads(payload)
        with self.lock:
            self.events.append({"t": time.time(), "topic": topic,
                                "data": data if data is not None else payload.decode(errors="replace")})

    def since(self, t0, topic=None):
        with self.lock:
            return [e for e in self.events if e["t"] >= t0 and (topic is None or e["topic"] == topic)]

    def wait_for(self, topic, pred, timeout, t0=None):
        t0 = t0 or time.time()
        end = time.time() + timeout
        while time.time() < end:
            for e in self.since(t0, topic):
                if isinstance(e["data"], dict) and pred(e["data"]):
                    return e
            time.sleep(0.05)
        return None


class Scenario:
    def __init__(self, host, port):
        self.rec = Recorder(host, port)
        self.op = Bus("scenario-operator", host, port)
        self.results = []
        self.n = 0

    def start(self):
        self.rec.bus.start()
        self.op.start()

    def check(self, req, desc, ok, evidence):
        self.results.append((req, desc, bool(ok), evidence))
        print(f"  [{'PASS' if ok else 'FAIL'}] {req}: {desc} -- {evidence}")

    def cmd(self, cmd, params=None, token=TOKEN):
        self.n += 1
        ref = f"S{self.n}"
        self.op.publish(Topics.OPS_CMD, {"ref": ref, "cmd": cmd, "params": params or {},
                                         "op_id": OP, "token": token})
        return ref

    def ack(self, ref, timeout=5.0, final=("ACK", "NACK", "TIMEOUT", "EXPIRED", "REJECTED", "NOT_SENT")):
        e = self.rec.wait_for(Topics.OPS_ACK, lambda d: d.get("ref") == ref and d.get("status") in final,
                              timeout, t0=time.time() - 10)
        return e["data"] if e else None

    def net(self, preset):
        self.op.publish(Topics.SIM_CHANNEL_SET, {"preset": preset})

    def link(self, state, timeout, t0=None):
        return self.rec.wait_for(Topics.OPS_LINK_STATE, lambda d: d.get("state") == state, timeout, t0)

    def inject_uplink(self, raw):
        """Put a hand-made frame straight onto the vehicle's receive side (fault injection)."""
        self.op.publish(Topics.RF_UP_RX, raw)

    # ------------------------------------------------------------------
    def run(self):
        print("\n== 1. Setup: link comes up")
        t0 = time.time()
        e = self.link("NORMAL", 12, t0)
        self.check("COM-004", "Link reaches NORMAL after start-up", e,
                   f"NORMAL after {e['t'] - t0:.1f} s" if e else "never reached NORMAL")

        print("\n== 2. Mission sent + acknowledged")
        ref = self.cmd("START_MISSION", {"mission_id": "IRON-HAWK", "destination": "OBJ-RAVEN"})
        a = self.ack(ref)
        self.check("COM-001", "Authorized START_MISSION reaches vehicle CAN bus",
                   self.rec.wait_for(Topics.CAN_CMD, lambda d: d.get("cmd") == "START_MISSION", 3, t0),
                   "vehicle/can/cmd carried START_MISSION")
        self.check("COM-002", "Operator receives ACK matching the command",
                   a and a["status"] == "ACK" and a["cmd"] == "START_MISSION",
                   f"ack={a}")

        print("\n== 3. Transit telemetry")
        time.sleep(3)
        t1 = time.time()
        time.sleep(2)
        tlm = self.rec.since(t1, Topics.OPS_TELEMETRY)
        last = tlm[-1]["data"]["status"]["teams"] if tlm else {}
        rate = len(tlm) / 2.0
        self.check("COM-003", "Status from Teams 1/2/4/5 reaches operator at >= 4 Hz",
                   rate >= 4 and all(k in last for k in ("t1", "t2", "t4", "t5")),
                   f"{rate:.1f} Hz; mission_state={last.get('t1', {}).get('mission_state')}, "
                   f"battery={last.get('t4', {}).get('battery_pct')}%")

        print("\n== 4. Communications quality degrades")
        t2 = time.time()
        self.net("degraded")
        e = self.link("DEGRADED", 8, t2)
        self.check("COM-005", "Degradation detected and reported to operator", e,
                   f"DEGRADED after {e['t'] - t2:.1f} s, loss={e['data']['loss_pct']}%, "
                   f"latency={e['data']['latency_ms']} ms" if e else "no DEGRADED state")
        time.sleep(3)
        t3 = time.time(); time.sleep(4)
        rate = len(self.rec.since(t3, Topics.OPS_TELEMETRY)) / 4.0
        self.check("COM-005", "Telemetry throttled to ~1 Hz while DEGRADED", rate <= 1.5, f"{rate:.2f} Hz")
        self.op.publish(Topics.SIM_FAULT, {"team": "t2", "fault": "ROUTE_BLOCKED"})
        ref = self.cmd("REROUTE", {"route": "ALTERNATE-2"})
        ref2 = self.cmd("SET_PAYLOAD", {"kg": 32})
        a, a2 = self.ack(ref, 10), self.ack(ref2, 10)
        self.check("COM-005", "Commands still delivered under degradation (reroute + payload change)",
                   a and a["status"] == "ACK" and a2 and a2["status"] == "ACK",
                   f"REROUTE {a and a['status']} rtt={a and a.get('rtt_ms')} ms tries={a and a.get('tries')}; "
                   f"SET_PAYLOAD {a2 and a2['status']}")

        print("\n== 5. Link lost")
        self.net("normal")
        self.link("NORMAL", 12, time.time())
        t4 = time.time()
        self.net("lost")
        # Team 4 raises an event as the link drops; it is checked in step 9 (TC-23). The outage
        # lasts about 6 s, longer than the radio's own 3.5 s of resends, so the team must resend it.
        self.t_lost_event = time.time()
        self.op.publish(Topics.SIM_FAULT, {"team": "t4", "fault": "OVERTEMP"})
        e = self.link("LOST", 8, t4)
        detect = e["t"] - t4 if e else None
        flag = self.rec.wait_for(Topics.CAN_LINK_STATE, lambda d: d.get("lost_flag") is True, 8, t4)
        nav = self.rec.wait_for(Topics.CAN_STATUS.format(team="t2"),
                                lambda d: d.get("nav_mode") == "LOST_COMMS_SAFE_STOP", 8, t4)
        ev = self.rec.wait_for(Topics.COMMS_EVENTS, lambda d: d.get("src") == "ground"
                               and d.get("event") == "LINK_STATE" and d.get("new") == "LOST", 1, t4)
        silence = ev["data"]["metrics"]["silence_s"] if ev else None
        self.check("COM-006", "LOST declared once silence exceeds 3.0 s (within one 0.1 s tick)",
                   silence is not None and 3.0 < silence <= 3.15 and detect <= 4.0,
                   f"silence at declaration={silence} s; {detect and round(detect, 2)} s after link was cut")
        self.check("COM-006", "Lost-link flag sent to Team 2; vehicle enters fallback",
                   flag and nav, f"lost_flag={bool(flag)}, t2 nav_mode={nav and nav['data']['nav_mode']}")
        ref = self.cmd("RESUME")
        a = self.ack(ref, 3)
        self.check("COM-006", "Command during LOST is refused, not queued",
                   a and a["status"] == "NOT_SENT", f"ack={a}")
        lost_start = t4 + (detect or 0)
        time.sleep(3)

        print("\n== 6. Link restored")
        t5 = time.time()
        self.net("normal")
        rec_e = self.link("RECOVERING", 5, t5)
        norm_e = self.link("NORMAL", 10, t5)
        sync = self.rec.wait_for(Topics.OPS_TELEMETRY, lambda d: d.get("sync") is True, 6, t5)
        cmds_while_lost = [x for x in self.rec.since(lost_start, Topics.CAN_CMD) if x["t"] < t5 + 0.5]
        self.check("COM-007", "State goes LOST -> RECOVERING -> NORMAL", rec_e and norm_e,
                   f"RECOVERING at +{rec_e and round(rec_e['t'] - t5, 1)} s, NORMAL at +{norm_e and round(norm_e['t'] - t5, 1)} s")
        self.check("COM-007", "Operator receives current status (SYNC) after recovery", sync,
                   f"sync teams={list(sync['data']['status']['teams']) if sync else None}")
        self.check("COM-007", "No stale command executed after recovery", not cmds_while_lost,
                   f"{len(cmds_while_lost)} commands reached CAN bus during/just after outage")

        print("\n== 7. Message validity (fault injection)")
        t6 = time.time()
        good = P.encode(P.make_body("CMD", "ground", "vehicle", 999,
                                    {"cmd": "EMERGENCY_STOP", "op_id": OP, "params": {}}, 0))
        corrupted = good.replace("EMERGENCY_STOP", "EMERGENCY_STOQ")
        self.inject_uplink(corrupted)
        forged = P.encode(P.make_body("CMD", "ground", "vehicle", 1000,
                                      {"cmd": "ABORT_MISSION", "op_id": "INTRUDER", "params": {}}, 0))
        self.inject_uplink(forged)
        stale = P.encode(P.make_body("CMD", "ground", "vehicle", 1001,
                                     {"cmd": "ABORT_MISSION", "op_id": OP, "params": {}}, 0,
                                     ts=time.time() - 30))
        self.inject_uplink(stale)
        ref = self.cmd("START_MISSION", token="not-the-token")
        time.sleep(1.5)
        ev = self.rec.since(t6, Topics.COMMS_EVENTS)
        crc_rej = [x for x in ev if x["data"].get("event") == "FRAME_REJECTED"]
        veh_rej = {x["data"].get("reason") for x in ev if x["data"].get("event") == "CMD_REJECTED_AT_VEHICLE"}
        bad_exec = [x for x in self.rec.since(t6, Topics.CAN_CMD)
                    if x["data"].get("cmd") in ("EMERGENCY_STOP", "EMERGENCY_STOQ", "ABORT_MISSION")]
        a = self.ack(ref, 2)
        self.check("COM-008", "Corrupted frame rejected by CRC-16", crc_rej,
                   f"{len(crc_rej)} rejected: {crc_rej[0]['data']['reason'] if crc_rej else '-'}")
        self.check("COM-008", "Unauthorized and stale commands rejected at vehicle",
                   {"unauthorized operator", "stale command"} <= veh_rej, f"reasons={sorted(veh_rej)}")
        self.check("COM-008", "Wrong operator token rejected at ground station",
                   a and a["status"] == "REJECTED", f"ack={a}")
        self.check("COM-008", "No invalid command reached the vehicle CAN bus", not bad_exec,
                   f"{len(bad_exec)} invalid commands executed")

        print("\n== 8. Subsystem fault + mission completion")
        t7 = time.time()
        self.op.publish(Topics.SIM_FAULT, {"team": "t4", "fault": "BUS_UNDERVOLT"})
        f = self.rec.wait_for(Topics.OPS_TELEMETRY,
                              lambda d: d["status"]["teams"].get("t4", {}).get("fault") == "BUS_UNDERVOLT", 5, t7)
        self.check("COM-003", "Simulated Team 4 fault reported to operator", f,
                   "fault=BUS_UNDERVOLT visible in operator telemetry" if f else "not seen")
        done = self.rec.wait_for(Topics.OPS_TELEMETRY,
                                 lambda d: d["status"]["teams"].get("t1", {}).get("mission_state") == "DELIVERED",
                                 60, t0)
        self.check("COM-003", "Operator receives final DELIVERED status", done,
                   f"delivered at +{done['t'] - t0:.0f} s" if done else "not delivered")

        all_cmds = self.rec.since(0, Topics.CAN_CMD)
        self.check("COM-006/008", "Every command on the CAN bus came from an authorized operator",
                   all(x["data"].get("op_id") == OP for x in all_cmds), f"{len(all_cmds)} commands audited")

        print("\n== 9. Team events and their confirmations")
        self.check_event("TC-22", "Event on a good link reaches the operator and is confirmed to the team",
                         "BUS_UNDERVOLT", t7, within=3)
        self.check_event("TC-23", "Event raised as the link drops arrives after recovery, exactly once, and is confirmed",
                         "OVERTEMP", self.t_lost_event, within=20, min_team_sends=2)

    def check_event(self, tc, desc, fault, t_raised, within, min_team_sends=1):
        raised = self.rec.wait_for(Topics.CAN_STATUS.format(team="t4"),
                                   lambda d: d.get("type") == "event" and d.get("fault") == fault, 2, t_raised)
        if not raised:
            self.check(f"{tc} (events)", desc, False, f"stand-in never raised the {fault} event")
            return
        eid = raised["data"]["event_id"]
        shown = self.rec.wait_for(Topics.OPS_EVENTS, lambda d: d.get("team") == "t4"
                                  and d["event"].get("event_id") == eid, within, t_raised)
        acked = self.rec.wait_for(Topics.CAN_EVENT_ACK.format(team="t4"),
                                  lambda d: d.get("event_id") == eid and d.get("status") == "DELIVERED", within, t_raised)
        copies = [e for e in self.rec.since(t_raised, Topics.OPS_EVENTS)
                  if e["data"].get("team") == "t4" and e["data"]["event"].get("event_id") == eid]
        team_sends = [e for e in self.rec.since(t_raised, Topics.CAN_STATUS.format(team="t4"))
                      if e["data"].get("type") == "event" and e["data"].get("event_id") == eid]
        self.check(f"{tc} (events)", desc,
                   shown and acked and len(copies) == 1 and len(team_sends) >= min_team_sends,
                   f"event {eid} shown to operator {len(copies)} time(s) at +{shown['t'] - t_raised:.1f} s; "
                   f"confirmed to team at +{acked['t'] - t_raised:.1f} s; team sent it {len(team_sends)} time(s)"
                   if shown and acked else f"shown={bool(shown)}, confirmed={bool(acked)}")

    def write_evidence(self, outdir, started):
        os.makedirs(outdir, exist_ok=True)
        with open(os.path.join(outdir, "events.jsonl"), "w") as f:
            for e in self.rec.events:
                f.write(json.dumps(e) + "\n")
        passed = sum(r[2] for r in self.results)
        lines = [f"# Operation IRON HAWK - Team 3 Comms Test Report", "",
                 f"- Run: {started:%Y-%m-%d %H:%M:%S}",
                 f"- Result: **{passed}/{len(self.results)} checks passed**",
                 f"- Raw evidence: `events.jsonl` ({len(self.rec.events)} messages)", "",
                 "| Req | Check | Result | Evidence |", "|---|---|---|---|"]
        for req, desc, ok, ev in self.results:
            lines.append(f"| {req} | {desc} | {'PASS' if ok else '**FAIL**'} | {str(ev).replace('|', '/')} |")
        with open(os.path.join(outdir, "report.md"), "w") as f:
            f.write("\n".join(lines) + "\n")
        return passed == len(self.results)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--embedded-broker", action="store_true")
    a = ap.parse_args()
    if a.embedded_broker:
        run_system.start_embedded_broker(a.port)
    Team2Autonomy.SPEED_PCT_PER_S = 3.0          # shorten the drive so the run takes ~1 minute
    started = datetime.now()
    sc = Scenario(a.host, a.port)
    sc.start()
    run_system.start(run_system.PARTS, a.host, a.port)
    sc.op.publish(Topics.SIM_CHANNEL_SET, {"preset": "normal"})
    sc.run()
    out = os.path.join("evidence", started.strftime("%Y%m%d-%H%M%S"))
    ok = sc.write_evidence(out, started)
    print(f"\nEvidence written to {out}/report.md")
    sys.exit(0 if ok else 1)
