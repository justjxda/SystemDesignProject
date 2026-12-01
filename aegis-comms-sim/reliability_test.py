"""Command reliability test (TC-21). Puts the fake radio on the DEGRADED setting, sends many
commands through the real ground and vehicle radios, and measures how many are acknowledged
within 5 s. One mission run sends only two commands on a poor link, so it cannot show how
often a command fails; this test can.

    python reliability_test.py --embedded-broker            # 100 commands, 30% loss
    python reliability_test.py --embedded-broker --commands 200 --seed 7

Pass rule: at least --target percent (default 99) of commands get an ACK within 5 s.
Writes evidence/<date-time>-reliability/report.md and events.jsonl.
"""
import argparse
import json
import os
import sys
import threading
import time
from datetime import datetime

import run_system
from aegis.bus import Bus, loads
from aegis.channel import RFChannel
from aegis.config import Topics
from aegis.ground_radio import GroundRadio
from aegis.vehicle_radio import VehicleRadio

OP, TOKEN = "OP-ALPHA", "alpha-demo-token"
FINAL = {"ACK", "NACK", "TIMEOUT", "EXPIRED", "REJECTED", "NOT_SENT"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--embedded-broker", action="store_true")
    ap.add_argument("--commands", type=int, default=100)
    ap.add_argument("--interval", type=float, default=0.5, help="seconds between commands")
    ap.add_argument("--preset", default="degraded")
    ap.add_argument("--seed", type=int, default=1, help="fake-radio random seed, for repeatable runs")
    ap.add_argument("--target", type=float, default=99.0, help="pass if this %% are ACKed within 5 s")
    a = ap.parse_args()

    if a.embedded_broker:
        run_system.start_embedded_broker(a.port)
    RFChannel(a.host, a.port, seed=a.seed).start()
    GroundRadio(a.host, a.port).start()
    VehicleRadio(a.host, a.port).start()

    lock = threading.Lock()
    events, finals, delivered, state = [], {}, set(), {"link": None}

    def record(topic, payload):
        d = loads(payload)
        with lock:
            events.append({"t": time.time(), "topic": topic, "data": d})
            if topic == Topics.OPS_ACK and d.get("status") in FINAL:
                finals.setdefault(d["ref"], d)
            elif topic == Topics.CAN_CMD:
                delivered.add(d.get("params", {}).get("ref"))
            elif topic == Topics.OPS_LINK_STATE:
                state["link"] = d.get("state")

    op = Bus("reliability-test", a.host, a.port)
    for t in (Topics.OPS_ACK, Topics.CAN_CMD, Topics.OPS_LINK_STATE, Topics.SIM_CHANNEL_SET, Topics.COMMS_EVENTS):
        op.subscribe(t, record)
    op.start()

    def wait_state(s, timeout):
        end = time.time() + timeout
        while time.time() < end:
            if state["link"] == s:
                return True
            time.sleep(0.05)
        return False

    print("Waiting for NORMAL ...")
    op.publish(Topics.SIM_CHANNEL_SET, {"preset": "normal"})
    if not wait_state("NORMAL", 15):
        sys.exit("link never reached NORMAL")
    op.publish(Topics.SIM_CHANNEL_SET, {"preset": a.preset})
    if a.preset != "normal" and not wait_state("DEGRADED", 10):
        sys.exit("link never reached DEGRADED")
    print(f"Link is {state['link']}; sending {a.commands} commands, one every {a.interval} s ...")

    started = datetime.now()
    for i in range(a.commands):
        ref = f"REL-{i:03d}"
        # the ref is also copied into params so the vehicle-bus copy can be matched to it
        op.publish(Topics.OPS_CMD, {"ref": ref, "cmd": "SET_PAYLOAD", "params": {"kg": float(i), "ref": ref},
                                    "op_id": OP, "token": TOKEN})
        time.sleep(a.interval)
    end = time.time() + 10
    while time.time() < end and len(finals) < a.commands:
        time.sleep(0.2)

    refs = [f"REL-{i:03d}" for i in range(a.commands)]
    ok = [r for r in refs if finals.get(r, {}).get("status") == "ACK" and finals[r].get("rtt_ms", 1e9) <= 5000]
    timeouts = [r for r in refs if finals.get(r, {}).get("status") == "TIMEOUT"]
    other = [r for r in refs if r not in ok and r not in timeouts]
    lost_both = [r for r in timeouts if r not in delivered]       # never reached the vehicle
    ack_lost = [r for r in timeouts if r in delivered]            # reached the vehicle, operator not told
    rtts = sorted(finals[r]["rtt_ms"] for r in ok)
    tries = [finals[r].get("tries", 1) for r in ok]
    rate = 100.0 * len(ok) / a.commands
    passed = rate >= a.target

    summary = {
        "Run": started.strftime("%Y-%m-%d %H:%M:%S"),
        "Radio setting": f"{a.preset} (seed {a.seed})",
        "Commands sent": a.commands,
        "ACKed within 5 s": f"{len(ok)} ({rate:.1f}%)",
        "TIMEOUT, never reached the vehicle": len(lost_both),
        "TIMEOUT, reached the vehicle but ACK lost": len(ack_lost),
        "Other final status": len(other),
        "Median round trip (ACKed)": f"{rtts[len(rtts) // 2]:.0f} ms" if rtts else "-",
        "Slowest round trip (ACKed)": f"{rtts[-1]:.0f} ms" if rtts else "-",
        "ACKed on first try": sum(1 for t in tries if t == 1),
        "Pass rule": f"at least {a.target:g}% ACKed within 5 s",
        "Result": "PASS" if passed else "FAIL",
    }
    out = os.path.join("evidence", started.strftime("%Y%m%d-%H%M%S") + "-reliability")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "events.jsonl"), "w") as f:
        for e in events:
            f.write(json.dumps(e) + "\n")
    lines = ["# Command Reliability Test (TC-21) - Team 3", "", "| Item | Value |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in summary.items()]
    if timeouts:
        lines += ["", "Commands that timed out: " + ", ".join(timeouts)]
    with open(os.path.join(out, "report.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    for k, v in summary.items():
        print(f"  {k:42} {v}")
    print(f"\nEvidence written to {out}/report.md")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
