"""Unit tests (fast, no broker needed):  python -m pytest -q"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from aegis import config as C
from aegis import protocol as P
from aegis.link_monitor import LinkMonitor, LinkState
from aegis.radio_base import TxQueue


# ---------- ICD decision 1: command prioritization ----------
def _degraded_tick(q):
    """What the radio sends in one 0.1 s tick while DEGRADED."""
    return [kind for _, _, _, kind in q.drain(C.TX_FRAMES_PER_TICK_DEGRADED)]


def test_emergency_stop_jumps_ahead_of_a_backlog():
    q = TxQueue()
    for i in range(10):                                   # backlog queued BEFORE the stop
        q.push(C.PRIO_TELEMETRY, f"tlm{i}", "TLM")
    q.push(C.COMMANDS["SET_PAYLOAD"], "payload", "SET_PAYLOAD")
    q.push(C.PRIO_HEARTBEAT, "hb", "HB")
    q.push(C.COMMANDS["EMERGENCY_STOP"], "stop", "EMERGENCY_STOP")
    first = _degraded_tick(q)
    assert first[0] == "EMERGENCY_STOP"                   # queued last, sent first
    assert first == ["EMERGENCY_STOP", "HB", "SET_PAYLOAD"]
    assert "TLM" not in first                             # telemetry waits for a later tick


def test_degraded_capacity_limits_frames_per_tick():
    q = TxQueue()
    for i in range(10):
        q.push(C.PRIO_TELEMETRY, f"tlm{i}", "TLM")
    assert len(_degraded_tick(q)) == C.TX_FRAMES_PER_TICK_DEGRADED
    assert len(q) == 10 - C.TX_FRAMES_PER_TICK_DEGRADED  # rest stays queued, not lost


def test_ack_is_never_stuck_behind_telemetry():
    q = TxQueue()
    for i in range(10):
        q.push(C.PRIO_TELEMETRY, f"tlm{i}", "TLM")
    q.push(C.PRIO_ACK, "ack", "ACK")
    assert _degraded_tick(q)[0] == "ACK"


def test_same_priority_keeps_arrival_order():
    q = TxQueue()
    q.push(C.COMMANDS["REROUTE"], "a", "REROUTE")
    q.push(C.COMMANDS["SET_PAYLOAD"], "b", "SET_PAYLOAD")
    assert [r for _, _, r, _ in q.drain(2)] == ["a", "b"]   # operator's order is kept


def test_stale_heartbeats_can_be_dropped_without_touching_commands():
    q = TxQueue()
    q.push(C.PRIO_HEARTBEAT, "hb1", "HB")
    q.push(C.COMMANDS["PAUSE"], "pause", "PAUSE")
    q.push(C.PRIO_HEARTBEAT, "hb2", "HB")
    q.drop_kind("HB")
    assert [k for _, _, _, k in q.drain(10)] == ["PAUSE"]


# ---------- DR-005 / DR-007: resend timing must fit inside the 5 s command age limit ----------
def test_last_copy_arrives_before_vehicle_age_limit():
    # last copy leaves at RESEND_STOP_S (+ up to half a tick) and may take MAX_ONE_WAY_DELAY_S
    worst_arrival = C.RESEND_STOP_S + 0.5 / C.HEARTBEAT_HZ + C.MAX_ONE_WAY_DELAY_S + 1 / C.HEARTBEAT_HZ
    assert worst_arrival < C.MAX_COMMAND_AGE_S


def test_timeout_not_reported_while_an_ack_could_still_arrive():
    assert C.TIMEOUT_REPORT_S >= C.RESEND_STOP_S + 2 * C.MAX_ONE_WAY_DELAY_S


def test_enough_copies_fit_in_the_window():
    copies = int(C.RESEND_STOP_S / C.RESEND_INTERVAL_S) + 1
    assert copies >= 8                         # was 5 tries, of which only 4 could arrive in time


# ---------- command catalogue (aegis/commands.py) ----------
def test_catalogue_codes_unique_and_only_stop_is_most_urgent():
    from aegis.commands import CATALOGUE
    codes = [row[1] for row in CATALOGUE.values()]
    assert len(codes) == len(set(codes))
    assert [n for n, row in CATALOGUE.items() if row[0] == 0] == ["EMERGENCY_STOP"]


def test_team5_commands_carried_and_their_names_translate():
    from aegis.commands import FROM_SOURCE_NAME
    for team5_name, ours in {"cmd.ack_fault": "ACK_FAULT", "cmd.update_payload": "UPDATE_PAYLOAD",
                             "cmd.abort": "ABORT", "cmd.return_to_origin": "RETURN_TO_ORIGIN",
                             "cmd.change_destination": "CHANGE_DESTINATION",
                             "cmd.assign_mission": "ASSIGN_PAYLOAD", "cmd.release": "RELEASE_PAYLOAD"}.items():
        assert FROM_SOURCE_NAME[team5_name] == ours
        assert ours in C.COMMANDS


def test_clearing_a_stop_never_overtakes_the_stop():
    assert C.COMMANDS["CLEAR_ESTOP"] > C.COMMANDS["EMERGENCY_STOP"]   # Team 4's E-Stop clear
    assert C.COMMANDS["ACK_FAULT"] > C.COMMANDS["EMERGENCY_STOP"]     # Team 5's payload-fault clear


def test_clear_estop_belongs_to_team4():
    from aegis.commands import CATALOGUE
    assert CATALOGUE["CLEAR_ESTOP"][2] == "Team 4"
    assert "NOT Team 4" in CATALOGUE["ACK_FAULT"][4]


def test_priority_table_matches_icd():
    assert C.COMMANDS["EMERGENCY_STOP"] == 0
    assert C.PRIO_ACK == 0
    assert max(C.COMMANDS.values()) < C.PRIO_TELEMETRY   # every command beats telemetry


# ---------- COM-008: CRC-16 validation ----------
def test_crc16_ccitt_standard_check_value():
    assert P.crc16_ccitt(b"123456789") == 0x29B1     # published CRC-16/CCITT-FALSE check value


def test_roundtrip_valid_frame():
    body = P.make_body("CMD", "ground", "vehicle", 1, {"cmd": "PAUSE", "op_id": "OP-ALPHA"})
    assert P.decode(P.encode(body)) == body


@pytest.mark.parametrize("i", range(0, 200, 7))
def test_any_single_character_change_is_rejected(i):
    raw = P.encode(P.make_body("CMD", "ground", "vehicle", 1, {"cmd": "EMERGENCY_STOP"}))
    i = i % len(raw)
    bad = raw[:i] + ("X" if raw[i] != "X" else "Y") + raw[i + 1:]
    with pytest.raises(P.InvalidFrame):
        P.decode(bad)


def test_garbage_rejected():
    for junk in ["", "hello", "{}", '{"body": 1, "crc": "0000"}', b"\xff\xfe"]:
        with pytest.raises(P.InvalidFrame):
            P.decode(junk)


# ---------- COM-004..007: link state machine (fake clock) ----------
def feed(mon, start, end, hz=10, latency=0.02, keep=lambda k: True):
    """Deliver heartbeats from start to end; `keep(k)` decides whether beat k arrives."""
    t, k = start, 0
    while t < end:
        if keep(k):
            mon.frame_received(t, t - latency, True)
        mon.evaluate(t)
        t, k = round(t + 1 / hz, 3), k + 1
    return mon


def test_startup_is_lost_then_recovering_then_normal():
    m = LinkMonitor()
    assert m.state == LinkState.LOST
    feed(m, 0, 1)
    assert m.state == LinkState.RECOVERING
    feed(m, 1, 3.5)
    assert m.state == LinkState.NORMAL


def test_degraded_on_packet_loss():
    m = feed(LinkMonitor(), 0, 5)
    feed(m, 5, 10, keep=lambda k: k % 10 >= 3)      # 30% loss
    assert m.state == LinkState.DEGRADED


def test_degraded_on_latency():
    m = feed(LinkMonitor(), 0, 5)
    feed(m, 5, 10, latency=0.45)
    assert m.state == LinkState.DEGRADED


def test_short_glitch_does_not_flap_state():
    m = feed(LinkMonitor(), 0, 5)
    feed(m, 5, 5.2, keep=lambda k: False)            # 0.2 s blip = 10% loss, under the 15% limit
    feed(m, 5.2, 6.5)
    assert m.state == LinkState.NORMAL


def test_lost_declared_after_timeout_not_before():
    m = feed(LinkMonitor(), 0, 5)
    for t in [5 + i / 10 for i in range(1, 29)]:      # up to 2.8 s of silence
        m.evaluate(t)
    assert m.state != LinkState.LOST
    m.evaluate(5 + C.LOST_TIMEOUT_S + 0.11)
    assert m.state == LinkState.LOST


def test_recovery_needs_3s_continuous():
    m = feed(LinkMonitor(), 0, 5)
    m.evaluate(9)                                    # lost
    assert m.state == LinkState.LOST
    feed(m, 9, 11)                                   # 2 s of frames
    feed(m, 11, 12, keep=lambda k: False)            # gap resets the recovery clock
    feed(m, 12, 14.5)
    assert m.state == LinkState.RECOVERING
    feed(m, 14.5, 15.6)
    assert m.state == LinkState.NORMAL


def test_state_change_callback_fires():
    seen = []
    m = LinkMonitor(on_change=lambda o, n, t: seen.append(n.value))
    feed(m, 0, 4)
    m.evaluate(10)
    assert seen == ["RECOVERING", "NORMAL", "LOST"]
