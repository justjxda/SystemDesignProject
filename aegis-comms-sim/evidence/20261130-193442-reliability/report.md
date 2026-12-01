# Command Reliability Test (TC-21) - Team 3

| Item | Value |
|---|---|
| Run | 2026-11-30 19:34:42 |
| Radio setting | degraded (seed 3) |
| Commands sent | 100 |
| ACKed within 5 s | 99 (99.0%) |
| TIMEOUT, never reached the vehicle | 0 |
| TIMEOUT, reached the vehicle but ACK lost | 1 |
| Other final status | 0 |
| Median round trip (ACKed) | 1177 ms |
| Slowest round trip (ACKed) | 4468 ms |
| ACKed on first try | 0 |
| Pass rule | at least 99% ACKed within 5 s |
| Result | PASS |

Commands that timed out: REL-059
