# Operation IRON HAWK - Team 3 Comms Test Report

- Run: 2026-11-18 10:52:33
- Result: **20/20 checks passed**
- Raw evidence: `events.jsonl` (3515 messages)

| Req | Check | Result | Evidence |
|---|---|---|---|
| COM-004 | Link reaches NORMAL after start-up | PASS | NORMAL after 0.5 s |
| COM-001 | Authorized START_MISSION reaches vehicle CAN bus | PASS | vehicle/can/cmd carried START_MISSION |
| COM-002 | Operator receives ACK matching the command | PASS | ack={'t': 1795020772.2754273, 'ref': 'S1', 'cmd': 'START_MISSION', 'status': 'ACK', 'msg_id': 'e02d91f691a1', 'rtt_ms': 252.8, 'tries': 1, 'reason': None} |
| COM-003 | Status from Teams 1/2/4/5 reaches operator at >= 4 Hz | PASS | 5.0 Hz; mission_state=EN_ROUTE, battery=98.4% |
| COM-005 | Degradation detected and reported to operator | PASS | DEGRADED after 1.4 s, loss=45.0%, latency=192.8 ms |
| COM-005 | Telemetry throttled to ~1 Hz while DEGRADED | PASS | 1.00 Hz |
| COM-005 | Commands still delivered under degradation (reroute + payload change) | PASS | REROUTE ACK rtt=2146.2 ms tries=2; SET_PAYLOAD ACK |
| COM-006 | LOST declared once silence exceeds 3.0 s (within one 0.1 s tick) | PASS | silence at declaration=3.03 s; 3.06 s after link was cut |
| COM-006 | Lost-link flag sent to Team 2; vehicle enters fallback | PASS | lost_flag=True, t2 nav_mode=LOST_COMMS_SAFE_STOP |
| COM-006 | Command during LOST is refused, not queued | PASS | ack={'t': 1795020794.4100819, 'ref': 'S4', 'cmd': 'RESUME', 'status': 'NOT_SENT', 'reason': 'link LOST'} |
| COM-007 | State goes LOST -> RECOVERING -> NORMAL | PASS | RECOVERING at +0.1 s, NORMAL at +3.1 s |
| COM-007 | Operator receives current status (SYNC) after recovery | PASS | sync teams=['t1', 't2', 't4', 't5'] |
| COM-007 | No stale command executed after recovery | PASS | 0 commands reached CAN bus during/just after outage |
| COM-008 | Corrupted frame rejected by CRC-16 | PASS | 1 rejected: CRC mismatch |
| COM-008 | Unauthorized and stale commands rejected at vehicle | PASS | reasons=['stale command', 'unauthorized operator'] |
| COM-008 | Wrong operator token rejected at ground station | PASS | ack={'t': 1795020799.6286464, 'ref': 'S5', 'cmd': 'START_MISSION', 'status': 'REJECTED', 'reason': 'operator not authorized'} |
| COM-008 | No invalid command reached the vehicle CAN bus | PASS | 0 invalid commands executed |
| COM-003 | Simulated Team 4 fault reported to operator | PASS | fault=BUS_UNDERVOLT visible in operator telemetry |
| COM-003 | Operator receives final DELIVERED status | PASS | delivered at +42 s |
| COM-006/008 | Every command on the CAN bus came from an authorized operator | PASS | 3 commands audited |
