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
