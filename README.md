# Project AEGIS: Team 3 Communications

Senior Problem class project. Team 3 owns the communications link between the operator station and the
autonomous AEGIS vehicle.

| What | Where |
|---|---|
| **Other teams: how our system works and how to run it** | [aegis-comms-sim/docs/GUIDE_FOR_OTHER_TEAMS.md](aegis-comms-sim/docs/GUIDE_FOR_OTHER_TEAMS.md) |
| The working simulation (Python) | [aegis-comms-sim/](aegis-comms-sim/) |
| Message topics reference | [aegis-comms-sim/docs/TOPICS.md](aegis-comms-sim/docs/TOPICS.md) |
| Requirements and acceptance criteria (v2) | `Requirements+Acceptance Criteria v2.xlsx` |

Also take a look at the other readme under the aegis folder for a more in depth how to. 

Quick start (Python 3.10+):

```
cd aegis-comms-sim
pip install -r requirements.txt
python scenario_iron_hawk.py --embedded-broker
```
