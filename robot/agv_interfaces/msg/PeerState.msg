# Broadcast by every AGV on /fleet/peers at 10 Hz (docs/traffic_protocol.md).
builtin_interfaces/Time stamp
uint16 agv_id
geometry_msgs/Pose2D pose
geometry_msgs/Twist velocity
AgvState state
string current_lane
string[] next_lanes
string[] holding_locks
string[] requested_locks
bool loaded
float32 speed_limit_m_s

uint8 OVERTAKE_NONE=0
uint8 OVERTAKE_REQUESTING=1
uint8 OVERTAKE_NOTIFYING=2
uint8 OVERTAKE_SHIFTING=3
uint8 OVERTAKE_PASSING=4
uint8 OVERTAKE_MERGING=5
uint8 OVERTAKE_DONE=6
uint8 OVERTAKE_ABORTING=7
uint8 overtake_phase
uint16 overtaking_agv_id             # 0 = none
LockAck[] acks
uint32 roster_version
