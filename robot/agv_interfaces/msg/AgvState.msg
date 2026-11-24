# AGV state machine value (docs/architecture.md section 4).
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
