# ROS 2 interfaces (`robot/agv_interfaces`)

ROS is used **only on the AGVs**. The PC never sees these types; `agv_agent` maps them to the fleet API
(`docs/fleet_api.md`). Units are SI (m, s, rad) unless the field name says otherwise.

## 1. Messages

### `AgvState.msg`
```
uint8 BOOTING=0
uint8 HOMING=1
uint8 IDLE=2
uint8 RUNNING_MISSION=3
uint8 MANUAL=4
uint8 PAUSED=5
uint8 CHARGING=6
uint8 ESTOP=7
uint8 FAULT=8
uint8 OFFLINE=9          # assigned by observers (peers / PC) only, never self-reported
uint8 value
```

### `AgvStatus.msg`
```
std_msgs/Header header
uint16 agv_id
AgvState state
geometry_msgs/Pose2D pose            # map frame
geometry_msgs/Twist velocity         # base_link frame (linear.x, linear.y, angular.z)
float32 battery_pct
float32 battery_voltage_v
float32 battery_current_a
bool charging
bool motion_enabled
bool estop_latched
float32 speed_limit_m_s              # effective limit right now
string map_id
string mission_id
uint16 mission_step
string current_node
string current_lane
float32 localization_score           # 0..1
uint32 active_fault_bits
```

### `PeerState.msg` (shared topic `/fleet/peers`, 10 Hz)
```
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
uint8 overtake_phase                 # OVERTAKE_NONE=0 .. OVERTAKE_ABORTING=7, see traffic_protocol.md §4
uint16 overtaking_agv_id             # 0 = none
LockAck[] acks                       # zone-lock acknowledgements, see traffic_protocol.md §2
uint32 roster_version
```

### `LockAck.msg`
```
uint16 agv_id                        # requester being acknowledged
string zone_id
uint32 request_seq
```

### `ZoneLockRequest.msg` / `ZoneLockGrant.msg` / `ZoneLockRelease.msg`
```
# ZoneLockRequest — published on /fleet/locks/request; also used as lease renewal at 2 Hz
builtin_interfaces/Time stamp
uint16 agv_id
string zone_id
bool loaded
uint32 request_seq
float32 lease_s                      # default 1.5

# ZoneLockGrant — published by the requester itself once it has decided it holds the zone
builtin_interfaces/Time stamp
uint16 agv_id
string zone_id
uint32 request_seq
builtin_interfaces/Time lease_expires

# ZoneLockRelease
builtin_interfaces/Time stamp
uint16 agv_id
string zone_id
uint32 request_seq
```
(The protocol is decentralised: there is no lock server; see `traffic_protocol.md`.)

### `RouteNode.msg`, `RouteLane.msg`, `RouteGraph.msg`
```
# RouteNode
string id
float64 x
float64 y
uint8 WAYPOINT=0
uint8 STATION=1
uint8 CHARGER=2
uint8 DOCK=3
uint8 type
float64 heading                      # rad, NaN = any

# RouteLane
string id
string from_node
string to_node
float32 width_m
uint8 ONE_WAY=0
uint8 TWO_WAY=1
uint8 direction
bool passing_allowed
float32 speed_limit_m_s
string lock_zone_id                  # empty = none

# RouteGraph
string graph_id
uint32 version
string map_id
string checksum                      # sha256 hex, see route_graph_format.md §3
RouteNode[] nodes
RouteLane[] lanes
```

### `MissionStep.msg`, `MissionRule.msg`, `MissionProgram.msg`
```
# MissionStep
uint8 GO_TO=0
uint8 WAIT_S=1
uint8 WAIT_FOR_SIGNAL=2
uint8 DOCK=3
uint8 CHARGE_UNTIL_PCT=4
uint8 LOOP=5
uint8 type
string target                        # node id (GO_TO, DOCK) or signal name (WAIT_FOR_SIGNAL)
float32 value                        # seconds (WAIT_S), percent (CHARGE_UNTIL_PCT), count (LOOP, 0 = forever)
float32 timeout_s                    # WAIT_FOR_SIGNAL only, 0 = forever
int8 loaded_after                    # -1 = unchanged, 0 = empty, 1 = loaded (for traffic priority)

# MissionRule
uint8 CHARGE_BELOW_PCT=0
uint8 type
float32 value
string target                        # charger node id; empty = nearest
float32 resume_above_pct             # default 80

# MissionProgram
string mission_id
uint32 version
string name
string checksum
MissionStep[] steps
MissionRule[] rules
```

### `SonarArray.msg`
```
std_msgs/Header header
float32[8] range_m                   # +inf = no echo
float32 min_range_m
float32 max_range_m
```

### `BaseStatus.msg`
```
# Base driver state, 10 Hz on /agv_<id>/base_status (agv_base_driver -> agv_agent).
# Mirrors the Mega STATUS frame (docs/serial_protocol.md section 3) plus the driver's own view.
std_msgs/Header header

# Link to the Arduino Mega
uint8 LINK_HELLO=0
uint8 LINK_CONFIG=1
uint8 LINK_READY=2
uint8 LINK_FAULT=3                   # protocol mismatch or rejected config: no motion until fixed
uint8 link_state
bool status_fresh                    # a Mega STATUS arrived within the last 0.5 s
string link_fault_reason

# Safety chain (Mega)
bool contactor_closed
bool enable_requested                # the driver asked for the contactor (dropped when the Mega opens it)
uint32 fault_bits                    # Mega fault bits (fleet_api.faults.MEGA_FAULT_BITS)
uint8 estop_inputs                   # bit0 E-stop A, bit1 E-stop B (1 = pressed / chain open)
uint8 bumpers                        # bit0 FL, bit1 FR, bit2 RL, bit3 RR (1 = pressed)
uint8[2] homing_state                # SteeringState.UNHOMED / HOMING / HOMED / FAILED

# Motion
bool motion_allowed                  # homed + contactor closed + link ready + no hub motor fault
string blocked_reason                # why not ("" when allowed)
uint8[2] motor_faults                # hub motor fault flags (HubMotorBus MotorFault)
string cmd_source                    # "none" | "manual" | "auto"

# Link quality
uint32 rx_crc_errors
uint32 resyncs
```

### `SteeringState.msg`
```
std_msgs/Header header
float32[2] angle_rad                 # measured, module 0 = left, 1 = right
float32[2] target_rad
uint8 UNHOMED=0
uint8 HOMING=1
uint8 HOMED=2
uint8 FAILED=3
uint8[2] homing_state
float32[2] wheel_speed_rpm
```

### `Alarm.msg`
```
builtin_interfaces/Time stamp
uint16 agv_id
string code                          # e.g. "E-STOP-01", see fault-code library (P2.4)
uint8 INFO=0
uint8 WARNING=1
uint8 ERROR=2
uint8 CRITICAL=3
uint8 severity
string message
string suggested_fix
bool active                          # false = cleared
```

### `HealthCheck.msg`, `HealthReport.msg`
```
# HealthCheck
string name                          # e.g. "lidar", "arduino_link", "hailo", "camera_front"
uint8 OK=0
uint8 WARN=1
uint8 ERROR=2
uint8 STALE=3
uint8 level
string message
float32 value                        # optional metric (Hz, °C, %), NaN = none

# HealthReport
std_msgs/Header header
uint16 agv_id
HealthCheck[] checks
float32 cpu_pct
float32 cpu_temp_c
float32 mem_pct
float32 disk_pct
float32 uptime_s
```

## 2. Services

| Service | Request | Response |
|---|---|---|
| `SetState.srv` | `string command` (`enable_motion`, `disable_motion`, `pause`, `resume`, `soft_estop`, `release_estop`, `clear_faults`), `string user`, `string role` | `bool ok, string message` |
| `SetSpeedLimit.srv` | `float32 speed_limit_m_s, string user` | `bool ok, string message, float32 applied_m_s` |
| `RunSelfTest.srv` | `string[] checks` (empty = all) | `bool ok, HealthReport report` |
| `LoadRouteGraph.srv` | `RouteGraph graph, bool force` (rollback) | `bool ok, string message` |
| `LoadMission.srv` | `MissionProgram program` | `bool ok, string message` |
| `StartMission.srv` | `string mission_id` | `bool ok, string message` |
| `HomeSteering.srv` | `uint8 module_mask` | `bool ok, string message` |

## 3. Actions

| Action | Goal | Feedback | Result |
|---|---|---|---|
| `GoToNode.action` | `string node_id` | `string current_lane, float32 distance_remaining_m` | `bool ok, string message` |
| `Dock.action` | `string dock_node_id` | `uint8 phase, float32 error_m` | `bool ok, string message` |
| `Calibrate.action` | `string procedure, string params_json` | `float32 progress, string step, string data_json` | `bool ok, string result_json` |

## 4. Topic map (per AGV namespace `/agv_<id>/`)

| Topic | Type | Rate |
|---|---|---|
| `cmd_vel` | `geometry_msgs/Twist` | ≤ 20 Hz |
| `cmd_vel_teleop` | `geometry_msgs/Twist` | 20 Hz (manual) |
| `odom` | `nav_msgs/Odometry` | 50 Hz |
| `imu` | `sensor_msgs/Imu` | 50 Hz |
| `scan` | `sensor_msgs/LaserScan` | ~10 Hz |
| `sonar` | `agv_interfaces/SonarArray` | ~4 Hz |
| `sonar/range_<n>` | `sensor_msgs/Range` | ~4 Hz (for the Nav2 range layer) |
| `steering_state` | `agv_interfaces/SteeringState` | 50 Hz |
| `base_status` | `agv_interfaces/BaseStatus` | 10 Hz |
| `battery` | `sensor_msgs/BatteryState` | 10 Hz |
| `status` | `agv_interfaces/AgvStatus` | 10 Hz |
| `alarms` | `agv_interfaces/Alarm` | event |
| `health` | `agv_interfaces/HealthReport` | 1 Hz |
| `camera_<front|rear>/detections` | `vision_msgs/Detection2DArray` | ≤ 15 Hz |

Shared (no namespace): `/fleet/peers` (`PeerState`), `/fleet/locks/request|grant|release`.
