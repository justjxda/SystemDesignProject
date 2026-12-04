# Team 3 Communications: Guide for the Other AEGIS Teams

**Short version:** Team 3 builds the link between the operator and the vehicle. Your
commands and status data travel through us. This guide explains what our simulation does,
what we send you, what we need from you, and how to run it on your own laptop in about 10 minutes.

---

## 1. What Team 3 does

```
   OPERATOR STATION                         AEGIS VEHICLE
   (Team 5 screen)                          (Teams 1, 2, 4, 5 on board)
         |                                         ^
         | commands                     commands   |   status
         v                                         |
   [Team 3 GROUND RADIO]  <--- 900 MHz radio --->  [Team 3 VEHICLE RADIO]
        ^      |                                         |
        |      +-- acknowledgements, status, link health-+
        +--------- back to the operator
```

We are responsible for four things:

1. **Delivering** operator commands to the vehicle, and status from the vehicle back to the operator.
2. **Confirming** every command: the operator always learns whether it arrived (ACK) or not.
3. **Checking** every message before it is used, and throwing away anything damaged or unauthorized.
4. **Watching the link** and telling everyone when it gets weak (DEGRADED) or drops (LOST).

We do **not** decide what the vehicle does with a command, or what it does when the link is lost.
That's your team's job. We deliver the message and raise the flag.

## 2. What the simulation is

We don't have real radios yet, so everything runs as Python programs on one laptop:

| Real system | In our simulation |
|---|---|
| The 900 MHz radio link | A "fake radio" program that can add delay, drop messages, scramble them, or cut the link, on command |
| Your team's vehicle software | Small **stand-in** programs that act like your team, so we can test before your code is ready |
| Wires and the vehicle's CAN bus | **MQTT**, a free messaging system. Programs send messages to named "topics", and anyone listening to a topic gets a copy |

When your real code is ready, you turn off your stand-in and connect your program instead.
Nothing on our side changes.

## 3. Link states: what DEGRADED and LOST mean

Both radios send a tiny "I'm still here" message (a **heartbeat**) 10 times a second.
By counting how many arrive and how late they are, each radio always knows which state the link is in:

| State | What it means | What we do | What it means for you |
|---|---|---|---|
| **NORMAL** | 15% or fewer messages lost, and messages arrive within 100 ms | Everything flows. Status is sent 5 times a second | Business as usual |
| **DEGRADED** | Still connected but poor: more than 15% lost **or** slower than 100 ms (for at least 1 s) | Keep working, but urgent messages go first (STOP before battery readings). Status slows to once a second | Expect slower updates. Commands still arrive |
| **LOST** | No valid message for **3.0 seconds** | Raise the **lost flag** to Team 2. Refuse new commands. Cancel commands still waiting for an ACK | **Team 2:** start the lost-comms fallback (currently a safe stop). **Team 5:** show "LOST" and the last known status |
| **RECOVERING** | Messages are back, but we wait for 3.0 s of steady signal before trusting them | Send the operator the vehicle's full current status | Wait; NORMAL comes next |

Why 3.0 seconds: at 25 mph the vehicle moves about 100 ft in 3 s. That's short enough to be safe,
and long enough that a 1-second radio flicker doesn't slam on the brakes.

**Commands from before an outage never run late.** During LOST new commands are refused
(status `NOT_SENT`), and the vehicle refuses any command older than 5 seconds.

## 4. What we reject

Before a command reaches your code, we throw it away if it:

- was **damaged** in transit (fails our CRC-16 checksum),
- comes from an operator who **isn't authorized**,
- is a command name we **don't recognize**,
- is **older than 5 seconds**.

We do **not** judge the content. A payload of 80 kg is delivered as sent; Team 5 decides if it's allowed.
Every command reaches you **once**, even if the radio had to resend it. (We resend every 0.5 s until
the vehicle confirms, for up to 3.5 s; the vehicle ignores repeat copies.)

## 5. What we send you, and what we need from you

| Team | We send you | You send us |
|---|---|---|
| **Team 1** Mission | Mission commands (`START_MISSION`, `NEW_MISSION`, `ABORT_MISSION`) on `vehicle/can/cmd` | Mission status on `vehicle/can/status/t1`, about 5 times a second |
| **Team 2** Navigation | Route and motion commands (`REROUTE`, `PAUSE`, `RESUME`, `EMERGENCY_STOP`) on `vehicle/can/cmd`, plus the **link state and lost flag** on `vehicle/can/link_state` | Navigation status on `vehicle/can/status/t2` |
| **Team 4** Power | Nothing yet (tell us if you need commands) | Power status on `vehicle/can/status/t4` |
| **Team 5** Operator + Payload | To the operator screen: ACKs on `aegis/ops/ack`, vehicle status on `aegis/ops/telemetry`, link health on `aegis/ops/link_state`. To the payload system: `SET_PAYLOAD` on `vehicle/can/cmd` | Operator commands on `aegis/ops/cmd`; payload status on `vehicle/can/status/t5` |

Every command goes to `vehicle/can/cmd`. Look at the `cmd` field and ignore the ones that aren't yours.

Any team can also send **events**: one-off things the operator must not miss, such as a fault.
Status is "newest wins", so an older status can be skipped. Events are different: each one is delivered
and confirmed back to you (section 6).

## 6. Message format

Every message is **JSON** (plain text, easy to read in any language). Examples:

**Operator command** (Team 5 → us, topic `aegis/ops/cmd`):
```json
{"ref": "R1", "cmd": "SET_PAYLOAD", "params": {"kg": 30}, "op_id": "OP-ALPHA", "token": "alpha-demo-token"}
```
`ref` is any label you choose, so you can match the reply to the command.

**Command reply** (us → Team 5, topic `aegis/ops/ack`):
```json
{"ref": "R1", "cmd": "SET_PAYLOAD", "status": "ACK", "rtt_ms": 180.4, "tries": 1, "reason": null}
```
`status` is first `SENT`, then one of: `ACK` delivered · `NACK` vehicle refused (see `reason`) ·
`TIMEOUT` no answer within 5.5 s · `EXPIRED` link lost while waiting · `REJECTED` bad login or unknown command ·
`NOT_SENT` link was LOST.

**Validated command** (us → vehicle teams, topic `vehicle/can/cmd`):
```json
{"msg_id": "a41bcfc43cf7", "cmd": "SET_PAYLOAD", "params": {"kg": 30.0}, "op_id": "OP-ALPHA"}
```

**Link state** (us → Team 2, topic `vehicle/can/link_state`):
```json
{"state": "LOST", "lost_flag": true}
```

**Link health** (us → Team 5 screen, topic `aegis/ops/link_state`):
```json
{"state": "DEGRADED", "loss_pct": 30.0, "latency_ms": 412.5, "silence_s": 0.08, "pending_commands": 0}
```

**Your status** (you → us, topic `vehicle/can/status/t1`, `t2`, `t4` or `t5`). Any JSON fields you like, up to 338 bytes:
```json
{"nav_mode": "DRIVING", "route": "PRIMARY", "progress_pct": 34.5}
```
We don't read inside your status; we forward it whole. No reply: each new status replaces the last.

**Your events** (you → us, the **same topic** as your status). Add `"type": "event"`, an `event_id` that
counts up and is never reused, and `ts` (the time you sent it):
```json
{"type": "event", "event_id": 42, "ts": 1796085928.09, "kind": "FAULT", "fault": "OVERTEMP"}
```

**Event confirmation** (us → you, topic `vehicle/can/event_ack/t1`, `t2`, `t4` or `t5`), sent when the
operator station has your event:
```json
{"event_id": 42, "status": "DELIVERED", "ts": 1796085928.21}
```
Keep each event until you see its confirmation, then delete it. If none arrives within **5 s**, send it again
with the **same** `event_id`. The operator sees each event only once, however many times you send it.
You don't need to watch the link state for this; the confirmation tells you.

**Events on the operator screen** (us → Team 5, topic `aegis/ops/events`):
```json
{"team": "t4", "link_state": "NORMAL", "event": {"type": "event", "event_id": 42, "kind": "FAULT", "fault": "OVERTEMP", "ts": 1796085928.09}}
```

**Vehicle status for the operator** (us → Team 5, topic `aegis/ops/telemetry`). We bundle all teams' status:
```json
{"sync": false, "link_state": "NORMAL",
 "status": {"teams": {"t1": {"mission_state": "EN_ROUTE"}, "t2": {"nav_mode": "DRIVING", "progress_pct": 34.5},
                      "t4": {"battery_pct": 97.8}, "t5": {"payload_kg": 30.0}}}}
```
`sync: true` means "this is the full status after the link came back".

**Commands we accept:** `EMERGENCY_STOP`, `PAUSE`, `RESUME`, `ABORT_MISSION`, `START_MISSION`,
`NEW_MISSION`, `REROUTE`, `SET_PAYLOAD`, plus Team 5's `ACK_FAULT`, `ABORT`, `RETURN_TO_ORIGIN`,
`ASSIGN_PAYLOAD`, `RELEASE_PAYLOAD`, `UPDATE_PAYLOAD` and `CHANGE_DESTINATION` (Team 5 may also use its own
`cmd.*` names), and Team 4's `CLEAR_ESTOP`. The full list is in `aegis/commands.py`. Need another one? Ask us;
it's a one-line change there.

**Two different stops:** Team 4's **E-Stop** stops the vehicle and is cleared only by `CLEAR_ESTOP`. Team 5's
**payload faults** are cleared by `ACK_FAULT`, which does not touch the E-Stop.

**Duplicates:** if our radio has to resend a command, the vehicle radio drops the extra copies, so your code
receives each command once. Two separate sends from the operator are two different commands, and both are delivered.

## 7. Run it yourself

**You need:** Python 3.10 or newer ([python.org](https://www.python.org/downloads/); on Windows, tick
"Add Python to PATH" during install) and this repository (green **Code** button on GitHub → **Download ZIP**,
or `git clone`).

Open a terminal in the `aegis-comms-sim` folder, then run these commands (on Mac, use `python3` instead of `python`):

**Step 1: install the three libraries (once):**
```
pip install -r requirements.txt
```

**Step 2: watch a full mission run by itself (about 1 minute).** It degrades the link, cuts it, restores it,
sends bad messages, and checks all 8 of our requirements:
```
python scenario_iron_hawk.py --embedded-broker
```
The pass/fail report is saved in the `evidence` folder.

**Step 3: drive it yourself with two terminals.**

Terminal 1, the system (shows every message moving through it):
```
python run_system.py --embedded-broker
```
Terminal 2, a stand-in operator screen. Type commands here:
```
python operator_console.py
```

Try these in terminal 2 and watch terminal 1:

| Type | What happens |
|---|---|
| `start` | Starts a mission; you get an ACK in about 0.2 s |
| `payload 30` | Changes the payload weight |
| `net degraded` | Makes the radio poor: link goes DEGRADED, updates slow down |
| `net lost` | Cuts the radio: after 3 s the link goes LOST and the vehicle stops |
| `net normal` | Restores the radio: RECOVERING, then NORMAL; the vehicle continues |
| `badauth` | Sends a command with a wrong password: REJECTED |
| `stop` | Emergency stop |
| `quit` | Exit (then press Ctrl+C in terminal 1) |

## 8. Connect your own code

1. Install an MQTT library for your language: Python `paho-mqtt`, JavaScript `mqtt`, C# `MQTTnet`, Java `Eclipse Paho`. Node-RED also works with no code.
2. Start our system **without your stand-in**, for example Team 2:
   ```
   python run_system.py --embedded-broker --no-stub t2
   ```
3. Connect to `localhost`, port `1883`, and use the topics in section 5.

A minimal Team 2 program in Python:
```python
import json, time
import paho.mqtt.client as mqtt

lost = False

def on_message(client, userdata, msg):
    global lost
    data = json.loads(msg.payload)
    if msg.topic == "vehicle/can/link_state":
        # repeated twice a second, so only act when the flag CHANGES
        if data["lost_flag"] and not lost:
            print("Link LOST: start fallback behaviour")
        elif lost and not data["lost_flag"]:
            print("Link is back:", data["state"])
        lost = data["lost_flag"]
    elif msg.topic == "vehicle/can/cmd":
        print("Command received:", data["cmd"], data["params"])

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_message = on_message
client.connect("localhost", 1883)
client.subscribe([("vehicle/can/link_state", 0), ("vehicle/can/cmd", 0)])
client.loop_start()

while True:   # report our status 5 times a second
    client.publish("vehicle/can/status/t2", json.dumps({"nav_mode": "DRIVING", "progress_pct": 42.0}))
    time.sleep(0.2)
```

**Only one copy of our system per MQTT server.** Two copies would each deliver every command, so you'd get
duplicates. If you see "Port 1883 is already in use", a `run_system.py` or `scenario_iron_hawk.py` window
is already open. Close it, or connect to it instead.

To run teams on **different laptops**, one person installs [Mosquitto](https://mosquitto.org/download/)
(a free MQTT server), and everyone uses that laptop's IP address instead of `localhost`
(`--host 192.168.x.x` for our programs).

## 9. Questions we still need you to answer

We assumed some things to get this working, such as the lost-comms behaviour, your status fields,
and the power available. The full list, with what we assumed for each, is in our
**Cross-Team Information Exchange** document. Please check your team's rows and tell us if anything is wrong.
