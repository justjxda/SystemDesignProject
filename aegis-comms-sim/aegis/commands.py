"""Team 3 command catalogue: every command the link will carry.

To add a command: add one line below, then tell the team that sends it. Nothing else in the
code needs to change. A command NOT listed here is rejected ("unknown command"), on purpose:
it stops typos and made-up commands from reaching the vehicle.

Columns:
  priority  0 = most urgent. When the link is DEGRADED only a few messages fit per 0.1 s,
            so lower numbers go first. EMERGENCY_STOP is the only priority 0 command, so a
            command that clears a stop (CLEAR_ESTOP, ACK_FAULT) can never overtake the stop itself.

Two different "stops" (agreed 12/04 with Teams 1, 4 and 5):
  Team 4 E-Stop        the vehicle's safety stop. Cleared ONLY by CLEAR_ESTOP (Team 4).
  Team 5 payload hold  Team 5's own hold on payload actions. ACK_FAULT clears payload faults;
                       Team 5's E-Stop hold is proposed to clear itself when Team 4 reports the
                       E-Stop cleared (Team 5's decision; nothing for Team 3 to carry).
  code      1-byte command code for the real CAN bus / binary radio frame (ICD v2.0, proposed)
  owner     the team whose software acts on the command (Team 3 only carries it)
  source    the sending team's own name for it, where it differs
  params    what goes in "params" (Team 3 does not check the values; the owner does)

Team 3 does not interpret params or check limits. It checks only that the sender is authorized,
the command is in this list, the message is intact (CRC-16) and no more than 5 s old, and it
delivers each command to the vehicle exactly once, even if the radio had to resend it.
"""

CATALOGUE = {
    # name                  priority  code   owner      source                   params
    "EMERGENCY_STOP":     (0, 0x01, "Team 2", None,                     "none"),
    "PAUSE":              (1, 0x02, "Team 2", None,                     "none"),
    "RESUME":             (1, 0x03, "Team 2", None,                     "none"),
    "ABORT_MISSION":      (1, 0x04, "Team 1", None,                     "none"),
    "ACK_FAULT":          (1, 0x05, "Team 5", "cmd.ack_fault",          "fault id; clears Team 5 payload faults only, NOT Team 4's E-Stop"),
    "ABORT":              (1, 0x06, "Team 5", "cmd.abort",              "mission_id; sent together with the mission cancel (ABORT_MISSION)"),
    "RETURN_TO_ORIGIN":   (1, 0x07, "Team 5", "cmd.return_to_origin",   "mission_id"),
    "CLEAR_ESTOP":        (1, 0x08, "Team 4", None,                     "none; the only way to clear an E-Stop, sent by the operator after the cause is checked"),
    "START_MISSION":      (2, 0x10, "Team 1", None,                     "mission_id, destination"),
    "NEW_MISSION":        (2, 0x11, "Team 1", None,                     "mission_id, destination"),
    "REROUTE":            (2, 0x12, "Team 2", None,                     "route"),
    "SET_PAYLOAD":        (2, 0x13, "Team 5", None,                     "kg"),
    "ASSIGN_PAYLOAD":     (2, 0x14, "Team 5", "cmd.assign_mission",     "set by Team 5"),
    "RELEASE_PAYLOAD":    (2, 0x15, "Team 5", "cmd.release",            "set by Team 5"),
    "UPDATE_PAYLOAD":     (2, 0x16, "Team 5", "cmd.update_payload",     "set by Team 5"),
    "CHANGE_DESTINATION": (2, 0x17, "Team 5", "cmd.change_destination", "mission_id, new destination"),
}

# What the radios use: name -> priority
COMMANDS = {name: row[0] for name, row in CATALOGUE.items()}

# Reverse lookup for teams that use their own names (e.g. "cmd.ack_fault" -> "ACK_FAULT")
FROM_SOURCE_NAME = {row[3]: name for name, row in CATALOGUE.items() if row[3]}
