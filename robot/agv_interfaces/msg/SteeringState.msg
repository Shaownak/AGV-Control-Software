std_msgs/Header header
float32[2] angle_rad                 # measured, module 0 = left, 1 = right
float32[2] target_rad
uint8 UNHOMED=0
uint8 HOMING=1
uint8 HOMED=2
uint8 FAILED=3
uint8[2] homing_state
float32[2] wheel_speed_rpm
