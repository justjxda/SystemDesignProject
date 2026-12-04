# Command Reliability Test (TC-21) - Team 3

| Item | Value |
|---|---|
| Run | 2026-11-30 20:43:52 |
| Radio setting | degraded (seed 1) |
| Commands sent | 100 |
| ACKed within 5 s | 99 (99.0%) |
| TIMEOUT, never reached the vehicle | 0 |
| TIMEOUT, reached the vehicle but ACK lost | 1 |
| Other final status | 0 |
| Median round trip (ACKed) | 1282 ms |
| Slowest round trip (ACKed) | 4525 ms |
| ACKed on first try | 0 |
| Pass rule | at least 99% ACKed within 5 s |
| Result | PASS |

Commands that timed out: REL-065
