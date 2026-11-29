"""Start the whole simulated AEGIS comms system in one process.

    python run_system.py                     # needs a broker (Mosquitto) on localhost:1883
    python run_system.py --embedded-broker   # starts a Python broker for you (no install)
    python run_system.py --no-stub t2        # Team 2 is running their real code instead
    python run_system.py --only ground --host 192.168.1.20   # one piece, on a shared broker

Then open another terminal and run:  python operator_console.py
"""
import argparse
import time

from aegis.channel import RFChannel
from aegis.ground_radio import GroundRadio
from aegis.stubs import ALL_STUBS
from aegis.vehicle_radio import VehicleRadio

PARTS = ["channel", "ground", "vehicle", *ALL_STUBS]


def start_embedded_broker(port=1883):
    """Start an amqtt broker in a background thread (fallback when Mosquitto isn't installed)."""
    import asyncio
    import socket
    import threading
    from amqtt.broker import Broker

    # Two systems on one broker would each act on every message (duplicate commands), so refuse.
    with socket.socket() as s:
        s.settimeout(1)
        if s.connect_ex(("127.0.0.1", port)) == 0:
            raise SystemExit(
                f"\nPort {port} is already in use: an MQTT broker (probably another run_system.py or\n"
                f"scenario_iron_hawk.py window) is already running. Close it first, or connect to it\n"
                f"without --embedded-broker, or pick another port with --port 1884.")

    cfg ={"listeners": {"default": {"type": "tcp", "bind": f"0.0.0.0:{port}"}},
           "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}}}
    ready = threading.Event()

    def run():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        broker = Broker(cfg, loop=loop)
        loop.run_until_complete(broker.start())
        ready.set()
        loop.run_forever()

    threading.Thread(target=run, daemon=True).start()
    if not ready.wait(10):
        raise RuntimeError("embedded broker failed to start")


def start(parts, host=None, port=None):
    started = []
    makers = {"channel": RFChannel, "ground": GroundRadio, "vehicle": VehicleRadio, **ALL_STUBS}
    for name in parts:
        started.append(makers[name](host, port).start())
    return started


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--embedded-broker", action="store_true")
    ap.add_argument("--only", nargs="+", choices=PARTS)
    ap.add_argument("--no-stub", nargs="+", default=[], choices=list(ALL_STUBS))
    ap.add_argument("--quiet", action="store_true", help="don't print the live backend log")
    a = ap.parse_args()
    if a.embedded_broker:
        start_embedded_broker(a.port)
        print(f"Embedded MQTT broker on port {a.port}")
    parts = a.only or [p for p in PARTS if p not in a.no_stub]
    if not a.quiet:                      # start the log first so it sees start-up too
        from aegis.backend_log import BackendLog
        BackendLog(a.host, a.port).start()
    start(parts, a.host, a.port)
    print("Running:", ", ".join(parts), "| Ctrl+C to stop")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
