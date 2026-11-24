builtin_interfaces/Time stamp
uint16 agv_id
string code                          # e.g. "ESTOP-HW", see the fault-code library (P2.4)
uint8 INFO=0
uint8 WARNING=1
uint8 ERROR=2
uint8 CRITICAL=3
uint8 severity
string message
string suggested_fix
bool active                          # false = cleared
