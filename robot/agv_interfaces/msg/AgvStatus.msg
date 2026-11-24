# Full status of one AGV, 10 Hz on /agv_<id>/status. Mapped to fleet_api AgvStatus by agv_agent.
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
