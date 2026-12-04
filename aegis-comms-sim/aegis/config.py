"""Team 3 configuration. Every number here traces to the ICD (ICD-TEAM3-COMMS-v1.0)
or is marked ASSUMPTION so it can be raised at the next cross-team meeting."""

BROKER_HOST = "localhost"
BROKER_PORT = 1883

# --- Link-state thresholds (ICD section 2, "Communication States") ---
NORMAL_MAX_LOSS = 0.15          # packet loss <= 15% -> NORMAL
NORMAL_MAX_LATENCY_S = 0.100    # latency <= 100 ms -> NORMAL
# ICD gap: DEGRADED is defined as 300-1000 ms, so 100-300 ms is undefined.
# ASSUMPTION: anything above the NORMAL limit counts as DEGRADED.
LOST_TIMEOUT_S = 3.0            # no valid frame for > 3.0 s -> LOST
RECOVER_HOLD_S = 3.0            # valid frames continuously for 3.0 s -> clear RECOVERING
RECOVER_MAX_GAP_S = 0.5         # ASSUMPTION: a gap > 0.5 s restarts the 3.0 s recovery clock
STATE_DEBOUNCE_S = 1.0          # ASSUMPTION: NORMAL<->DEGRADED must hold 1 s (stops flapping)
METRIC_WINDOW_S = 2.0           # ASSUMPTION: loss/latency measured over a 2 s sliding window

# --- Rates ---
HEARTBEAT_HZ = 10               # ASSUMPTION: heartbeat both directions at 10 Hz
TELEMETRY_HZ_NORMAL = 5         # ICD INT-COM-04: 5-10 Hz (Team 5 to confirm 5 vs 10)
TELEMETRY_HZ_DEGRADED = 1       # ICD: telemetry throttled to 1 Hz when DEGRADED
TX_FRAMES_PER_TICK_NORMAL = 50  # ASSUMPTION: simulated radio capacity per 100 ms tick
TX_FRAMES_PER_TICK_DEGRADED = 3 # ASSUMPTION: capacity shrinks when degraded -> priority matters

# --- Command handshake (System Architecture: "Command Handshakes") ---
# Resend rule (DR-005 / DR-007 fix, build 1.2). Same rule in NORMAL and DEGRADED:
#   resend every 0.5 s until the ACK arrives, send no new copies after 3.5 s, report TIMEOUT at 5.5 s.
# NORMAL: a round trip is about 0.2-0.4 s, so 0.5 s notices a lost command quickly.
# DEGRADED: a round trip can take up to 2 s (ICD: up to 1.0 s each way), so waiting for the ACK
# would leave time for only 2 tries; copies are sent anyway because the vehicle runs each
# message ID once and simply re-ACKs repeats.
RESEND_INTERVAL_S = 0.5         # ASSUMPTION (team to confirm): time between copies
RESEND_STOP_S = 3.5             # last copy + up to 1.0 s delay + margin must arrive before MAX_COMMAND_AGE_S
TIMEOUT_REPORT_S = 5.5          # last copy (3.5 s) + up to 2 s round trip: after this no ACK can still come
MAX_COMMAND_AGE_S = 5.0         # ASSUMPTION: vehicle rejects commands older than this (no stale commands, COM-007)
MAX_ONE_WAY_DELAY_S = 1.0       # ICD v1.0 upper end of DEGRADED latency; used to check the numbers above

# --- Authorization (COM-008). Pending Team 1 answer on who owns authorization. ---
AUTHORIZED_OPERATORS = {"OP-ALPHA": "alpha-demo-token", "OP-BRAVO": "bravo-demo-token"}

# Command catalogue (name -> priority, 0 = most urgent) lives in its own file so it can be
# shared and changed without touching anything else: see aegis/commands.py.
try:
    from .commands import COMMANDS  # noqa: E402
except ImportError:
    # config.py loaded on its own by file path (the integration tests do this because Team 5 also
    # has a package named "aegis"): load commands.py from this same folder the same way.
    import importlib.util as _ilu
    import os as _os
    _spec = _ilu.spec_from_file_location(
        "team3_commands", _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "commands.py"))
    _commands = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_commands)
    COMMANDS = _commands.COMMANDS
PRIO_HEARTBEAT = 1
PRIO_ACK = 0
PRIO_EVENT = 1                  # team events (faults etc.) go before routine telemetry
PRIO_TELEMETRY = 3

# Team events (build 1.3). Teams publish {"type": "event", "event_id": n, "ts": ..., ...} on their
# status topic; we confirm each one on vehicle/can/event_ack/<team> once the ground station has it.
EVENT_MAX_BYTES = 338           # agreed with the sending team (Team 1 SubsystemMessage limit)
TEAM_EVENT_RESEND_S = 5.0       # what the teams do: resend an unconfirmed event after 5 s


class Topics:
    """MQTT topic contract. This is the software ICD other teams code against."""
    # Operator station (Team 5) <-> Team 3 ground radio  (INT-COM-01)
    OPS_CMD = "aegis/ops/cmd"
    OPS_ACK = "aegis/ops/ack"
    OPS_TELEMETRY = "aegis/ops/telemetry"
    OPS_LINK_STATE = "aegis/ops/link_state"
    # Simulated RF air gap (INT-COM-02 uplink, INT-COM-03 downlink)
    RF_UP_TX, RF_UP_RX = "rf/up/tx", "rf/up/rx"
    RF_DOWN_TX, RF_DOWN_RX = "rf/down/tx", "rf/down/rx"
    # Simulated vehicle CAN bus
    CAN_CMD = "vehicle/can/cmd"                 # validated commands to vehicle subsystems
    CAN_STATUS = "vehicle/can/status/{team}"    # INT-COM-04 telemetry from t1/t2/t4/t5
    CAN_STATUS_ALL = "vehicle/can/status/+"
    CAN_LINK_STATE = "vehicle/can/link_state"   # INT-COM-05 lost-link flag for Team 2
    CAN_EVENT_ACK = "vehicle/can/event_ack/{team}"  # INT-COM-08 event confirmations back to each team
    OPS_EVENTS = "aegis/ops/events"             # team events delivered to the operator station
    # Test / simulation control (not part of the real system)
    SIM_CHANNEL_SET = "sim/channel/set"
    SIM_CHANNEL_STATE = "sim/channel/state"
    SIM_FAULT = "sim/fault"
    COMMS_EVENTS = "aegis/comms/events"         # validation rejects, retries, expiries (test evidence)
