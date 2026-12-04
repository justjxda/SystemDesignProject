"""Stand-in operator station (Team 5 owns the real one). Type commands; watch acks,
link state and vehicle status scroll by.

  start [mission_id] [destination]   stop | pause | resume | abort
  reroute [route]                    payload <kg>
  badauth                            send a command with a wrong token (should be REJECTED)
  net normal|degraded|noisy|lost     change the simulated RF channel
  fault t2 ROUTE_BLOCKED | fault t4 BUS_UNDERVOLT   (Team 4 faults also arrive as events)
  send <COMMAND> [json params]       any command in aegis/commands.py, e.g. send ACK_FAULT
  wait <seconds>                     pause (handy for scripted demos)
  status                             print the latest status      quit
"""
import argparse
import itertools
import json
import time

from aegis.bus import Bus, loads
from aegis.config import Topics

OP, TOKEN = "OP-ALPHA", "alpha-demo-token"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host"); ap.add_argument("--port", type=int)
    ap.add_argument("--quiet", action="store_true", help="don't print every telemetry update")
    a = ap.parse_args()
    bus = Bus("operator", a.host, a.port)
    latest = {"state": None, "tlm": None}
    refs = itertools.count(1)

    def on_state(t, p):
        s = loads(p) or {}
        if s.get("state") != latest["state"]:
            print(f"\n*** LINK {s.get('state')}  loss={s.get('loss_pct')}%  latency={s.get('latency_ms')} ms")
        latest["state"] = s.get("state")

    def on_ack(t, p):
        print(f"\n<< {json.dumps(loads(p))}")

    def on_tlm(t, p):
        latest["tlm"] = loads(p)
        if latest["tlm"] and latest["tlm"].get("sync"):
            print(f"\n<< SYNC after recovery: {json.dumps(latest['tlm']['status']['teams'])}")

    def on_event(t, p):
        m = loads(p) or {}
        ev = {k: v for k, v in (m.get("event") or {}).items() if k not in ("type", "ts")}
        print(f"\n!! EVENT from {m.get('team')}: {json.dumps(ev)}")

    bus.subscribe(Topics.OPS_EVENTS, on_event)
    bus.subscribe(Topics.OPS_LINK_STATE, on_state)
    bus.subscribe(Topics.OPS_ACK, on_ack)
    bus.subscribe(Topics.OPS_TELEMETRY, on_tlm)
    bus.start()

    def send(cmd, params=None, token=TOKEN):
        bus.publish(Topics.OPS_CMD, {"ref": f"R{next(refs)}", "cmd": cmd, "params": params or {},
                                     "op_id": OP, "token": token})

    print(__doc__)
    while True:
        try:
            parts = input("operator> ").replace("﻿", "").split()   # strip BOM from piped input
        except (EOFError, KeyboardInterrupt):
            break
        if not parts:
            continue
        c, args = parts[0].lower(), parts[1:]
        if c == "quit":
            break
        elif c == "start":
            send("START_MISSION", {"mission_id": args[0] if args else "IRON-HAWK",
                                   "destination": args[1] if len(args) > 1 else "OBJ-1"})
        elif c in ("stop", "pause", "resume", "abort"):
            send({"stop": "EMERGENCY_STOP", "abort": "ABORT_MISSION"}.get(c, c.upper()))
        elif c == "reroute":
            send("REROUTE", {"route": args[0] if args else "ALTERNATE"})
        elif c == "payload" and args:
            send("SET_PAYLOAD", {"kg": float(args[0])})
        elif c == "badauth":
            send("START_MISSION", token="wrong")
        elif c == "net" and args:
            bus.publish(Topics.SIM_CHANNEL_SET, {"preset": args[0]})
        elif c == "fault" and len(args) == 2:
            bus.publish(Topics.SIM_FAULT, {"team": args[0], "fault": args[1]})
        elif c == "send" and args:
            # any command in aegis/commands.py, e.g.  send ACK_FAULT {"fault": "E-STOP"}
            try:
                params = json.loads(" ".join(args[1:])) if len(args) > 1 else {}
            except ValueError:
                print('params must be JSON, e.g.  send CHANGE_DESTINATION {"destination": "OBJ-2"}')
                continue
            send(args[0], params)
        elif c == "wait" and args:
            time.sleep(float(args[0]))
        elif c == "status":
            print(json.dumps(latest, indent=2))
        else:
            print("unknown command")
        time.sleep(0.1)
    bus.stop()


if __name__ == "__main__":
    main()
