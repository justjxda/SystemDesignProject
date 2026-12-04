# Project AEGIS: Team 3 Communications

Senior Problem class project. Team 3 owns the communications link between the operator station and the
autonomous AEGIS vehicle.

| What | Where |
|---|---|
| **Other teams: how our system works and how to run it** | [aegis-comms-sim/docs/GUIDE_FOR_OTHER_TEAMS.md](aegis-comms-sim/docs/GUIDE_FOR_OTHER_TEAMS.md) |
| The working simulation (Python) | [aegis-comms-sim/](aegis-comms-sim/) |


Also take a look at the other readme under the aegis folder for a more in depth how to. 

Quick start (Python 3.10+):

```
cd aegis-comms-sim
pip install -r requirements.txt
python scenario_iron_hawk.py --embedded-broker
```
More in depth breakdown. Including how to run it yourself and not just the automated scenario

# AEGIS Team 3: Communications Subsystem Simulation

Project AEGIS is a (fictional) autonomous ground vehicle that delivers supplies. Five teams each
build one part. **Team 3 builds the communications link** between the operator and the vehicle:
it carries commands out, brings status back, and reports how healthy the link is.

We don't have radio hardware, so this repository **simulates** the whole link in Python. It runs on
any laptop, and the other teams can plug their own code into it.

> **Other teams: start with [docs/GUIDE_FOR_OTHER_TEAMS.md](docs/GUIDE_FOR_OTHER_TEAMS.md).**
> It explains what we send you, what we need from you, and how to run this in 10 minutes.

## What it does, in one picture

```
 operator console ──commands──▶ GROUND RADIO ──▶ [fake radio link] ──▶ VEHICLE RADIO ──▶ vehicle teams 1, 2, 4, 5
 (stand-in for Team 5) ◀─ACKs, status, link health── ◀────────────── ◀── status ──── (stand-ins until real code is ready)
```

- **Ground radio / vehicle radio:** Team 3's real logic. Checks every message, confirms delivery, resends lost commands, delivers and confirms team events (such as faults), and tracks the link state.
- **Fake radio link:** can be told to drop, delay, scramble or cut messages, so we can test bad conditions without hardware.
- **Stand-ins:** tiny programs pretending to be the other teams. Each team replaces its stand-in with real code later.
- **MQTT:** the free messaging system all the pieces talk through (it plays the role of the wires).


## Quick start

Needs **Python 3.10+**. In this folder (Mac: use `python3`):

```
pip install -r requirements.txt
```
```
python scenario_iron_hawk.py --embedded-broker
```
That runs a full mission automatically: normal, degraded, lost, recovered, and bad messages. It
checks all 8 requirements and saves a pass/fail report in `evidence/`.

**To drive it yourself**, open two terminals:

```
python run_system.py --embedded-broker
```
```
python operator_console.py
```
Type in the second terminal (`start`, `payload 30`, `net degraded`, `net lost`, `net normal`, `badauth`, `stop`, `quit`)
and watch the first terminal show each message moving through the system.

`--embedded-broker` starts a built-in MQTT server, so you don't need to install anything else.

## The four link states

| State | Meaning | What happens |
|---|---|---|
| NORMAL | 15% or fewer messages lost, under 100 ms delay | Everything flows; status 5 times a second |
| DEGRADED | Worse than that, but still connected | Urgent messages first; status slows to once a second |
| LOST | Nothing valid received for 3.0 s | Vehicle told to start its fallback (safe stop); new commands refused |
| RECOVERING | Messages are back | Wait for 3.0 s of steady signal, send full status, then NORMAL |


## What's in this folder

| Path | What it is |
|---|---|
| `docs/GUIDE_FOR_OTHER_TEAMS.md` | **Start here** if you're on another team |
| `docs/TOPICS.md` | Reference list of every message topic and its fields |
| `run_system.py` | Starts the whole simulated system and prints a live log |
| `operator_console.py` | Stand-in operator screen you type commands into |
| `scenario_iron_hawk.py` | Automated end-to-end test that writes evidence |
| `reliability_test.py` | Sends 100 commands over a poor link and measures how many are ACKed within 5 s (TC-21, target 99%) |
| `aegis/ground_radio.py`, `aegis/vehicle_radio.py` | Team 3's two radios |
| `aegis/protocol.py` | Message format and CRC-16 damage check |
| `aegis/link_monitor.py` | Decides NORMAL / DEGRADED / LOST / RECOVERING |
| `aegis/radio_base.py` | Priority queue (urgent messages first) and heartbeat loop |
| `aegis/channel.py` | The fake radio link |
| `aegis/stubs.py` | Stand-ins for Teams 1, 2, 4, 5 |
| `aegis/backend_log.py` | The readable live log shown by `run_system.py` |
| `aegis/commands.py` | The command list: every command the link carries, with priority, CAN code and owner |
| `aegis/config.py` | Every threshold and timing value, with where it came from |
| `tests/` | 48 fast unit tests: `python -m pytest -q tests` |
| `evidence/` | Saved test runs (`report.md` = results, `events.jsonl` = every message) |
| `nodered/` | Optional visual monitor for [Node-RED](https://nodered.org) |

## Useful options

| Command | Use |
|---|---|
| `python run_system.py --embedded-broker --no-stub t2` | Run without Team 2's stand-in (Team 2 connects its real code) |
| `python run_system.py --host 192.168.1.20` | Use a shared MQTT server on another laptop |
| `python run_system.py --embedded-broker --quiet` | Hide the live log |
| `python reliability_test.py --embedded-broker` | Command reliability test on a poor link (about 1 minute; close other system windows first) |
