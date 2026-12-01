# Command Reliability Test (TC-21) - Team 3

| Item | Value |
|---|---|
| Run | 2026-11-30 19:13:55 |
| Radio setting | degraded (seed 1) |
| Commands sent | 100 |
| ACKed within 5 s | 93 (93.0%) |
| TIMEOUT, never reached the vehicle | 0 |
| TIMEOUT, reached the vehicle but ACK lost | 2 |
| Other final status | 5 |
| Median round trip (ACKed) | 2106 ms |
| Slowest round trip (ACKed) | 4929 ms |
| ACKed on first try | 43 |
| Pass rule | at least 99% ACKed within 5 s |
| Result | FAIL |

Commands that timed out: REL-036, REL-089
