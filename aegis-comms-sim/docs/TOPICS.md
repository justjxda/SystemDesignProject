# Message Topics Reference (Team 3)

This is the quick-reference list of every message in the simulation. For explanations and
examples, read [GUIDE_FOR_OTHER_TEAMS.md](GUIDE_FOR_OTHER_TEAMS.md) first.

**How it works:** programs connect to an MQTT server (`localhost`, port `1883` by default). A program
**publishes** a JSON message to a named **topic**, and every program **subscribed** to that topic gets a copy.
Any language with an MQTT library works.

The interface IDs (INT-COM-xx) match ICD v2.0.

## Topics other teams use

| ID | Topic | Sent by | Received by | How often | Fields |
|---|---|---|---|---|---|
| INT-COM-01 | `aegis/ops/cmd` | Team 5 operator station | Team 3 | When the operator acts | `ref`, `cmd`, `params`, `op_id`, `token` |
| INT-COM-07 | `aegis/ops/ack` | Team 3 | Team 5 | For every command | `ref`, `cmd`, `status`, `msg_id`, `rtt_ms`, `tries`, `reason` |
| INT-COM-07 | `aegis/ops/telemetry` | Team 3 | Team 5, Team 1 | 5/s normal, 1/s degraded | `vehicle_ts`, `sync`, `link_state`, `status.teams.{t1,t2,t4,t5}` |
| INT-COM-07 | `aegis/ops/link_state` (kept by server) | Team 3 | Team 5 | 2/s and on change | `state`, `loss_pct`, `latency_ms`, `silence_s`, `last_status_at`, `pending_commands` |
| INT-COM-06 | `vehicle/can/cmd` | Team 3 | Teams 1, 2, 4, 5 on the vehicle | Once per command | `msg_id`, `cmd`, `params`, `op_id` (already checked) |
| INT-COM-04 | `vehicle/can/status/t1`, `t2`, `t4`, `t5` | Each vehicle team | Team 3 | Status about 1-5/s; events when they happen | Status: your own fields, up to 338 bytes. Events: add `type: "event"`, `event_id` (counts up), `ts` |
| INT-COM-05 | `vehicle/can/link_state` (kept by server) | Team 3 | Team 2 | 2/s and on change | `state`, `lost_flag` |
| INT-COM-08 | `vehicle/can/event_ack/t1`, `t2`, `t4`, `t5` | Team 3 | The team that sent the event | Once per event received (again for each repeat) | `event_id`, `status: "DELIVERED"`, `ts` |
| INT-COM-07 | `aegis/ops/events` | Team 3 | Team 5 | Once per event (repeats are not shown again) | `team`, `link_state`, `event` (the team's event as sent) |

**Status or event?** Status is "newest wins": we keep only the latest and never confirm it. An event is
delivered once and confirmed on `vehicle/can/event_ack/<team>`. Keep it until confirmed, and resend it with the
same `event_id` if no confirmation arrives within 5 s.

"Kept by server" (retained) means a program that connects late immediately gets the latest value.

## Command `status` values (on `aegis/ops/ack`)

| Status | Meaning |
|---|---|
| `SENT` | Sent; waiting for the vehicle's reply |
| `ACK` | Vehicle received it and passed it on |
| `NACK` | Vehicle refused it; `reason` says why (unauthorized, unknown, too old) |
| `TIMEOUT` | No reply within 5.5 s (we resend every 0.5 s for the first 3.5 s) |
| `EXPIRED` | Link was lost while waiting |
| `REJECTED` | Ground station refused it: wrong operator login or unknown command |
| `NOT_SENT` | Link was LOST, so it was not sent |

## Commands

| Command | Priority (0 = most urgent) | Parameters |
|---|---|---|
| `EMERGENCY_STOP` | 0 | none |
| `PAUSE`, `RESUME`, `ABORT_MISSION` | 1 | none |
| `START_MISSION`, `NEW_MISSION` | 2 | `mission_id`, `destination` |
| `REROUTE` | 2 | `route` |
| `SET_PAYLOAD` | 2 | `kg` (no limit set by comms) |
| `CLEAR_ESTOP` (Team 4) | 1 | none. The **only** way to clear an E-Stop; the operator sends it after checking the cause |
| `ACK_FAULT` (Team 5: `cmd.ack_fault`) | 1 | fault id. Clears Team 5 **payload** faults only, not Team 4's E-Stop |
| `ABORT` (`cmd.abort`), `RETURN_TO_ORIGIN` (`cmd.return_to_origin`) | 1 | set by Team 5 |
| `ASSIGN_PAYLOAD` (`cmd.assign_mission`), `RELEASE_PAYLOAD` (`cmd.release`) | 2 | set by Team 5 |
| `UPDATE_PAYLOAD` (`cmd.update_payload`), `CHANGE_DESTINATION` (`cmd.change_destination`) | 2 | set by Team 5 |

The full list, with CAN codes and owners, is in `aegis/commands.py`. Team 5 may send either our name or
its own (`cmd.ack_fault` works the same as `ACK_FAULT`). Any other name is rejected as an unknown command.

Demo operators: `OP-ALPHA` / `alpha-demo-token` and `OP-BRAVO` / `bravo-demo-token` (set in `aegis/config.py`).

## Internal and test-only topics (other teams can ignore these)

| Topic | Purpose |
|---|---|
| `rf/up/tx`, `rf/up/rx`, `rf/down/tx`, `rf/down/rx` | The simulated radio link between our two radios (CRC-checked frames) |
| `aegis/comms/events` | Our log of rejections, resends and state changes (test evidence) |
| `sim/channel/set` | Change the fake radio: `{"preset": "normal"}`, `"degraded"`, `"noisy"` or `"lost"` |
| `sim/channel/state` | Current fake-radio settings |
| `sim/fault` | Inject a stand-in fault: `{"team": "t2", "fault": "ROUTE_BLOCKED"}` |

## Open questions for other teams

Our assumptions (lost-comms behaviour, your status fields, telemetry rate, authorization) are tracked
in the Cross-Team Information Exchange document. Please check your team's rows.
