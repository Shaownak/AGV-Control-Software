"""Fault-code library: every alarm code with severity, category, cause and suggested fix (P2.4).

One source of truth for the AGV agent, fake_agv, the backend (served at GET /api/v1/faults) and the UI.
`AgvStatus.fault_bits` carries the Arduino Mega fault bits of docs/serial_protocol.md section 3; `MEGA_FAULT_BITS`
maps each bit to its code (a test checks it against firmware/agv_mega/lib/fcs_logic/src/fcs_safety.h).
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from .models import FleetModel, Severity


class FaultCategory(StrEnum):
    SAFETY = "safety"
    POWER = "power"
    DRIVE = "drive"
    SENSORS = "sensors"
    NAVIGATION = "navigation"
    TRAFFIC = "traffic"
    COMPUTE = "compute"
    CONFIG = "config"
    NETWORK = "network"
    MISSION = "mission"


class FaultInfo(FleetModel):
    code: str
    severity: Severity
    category: FaultCategory
    title: str
    cause: str
    fix: list[str] = Field(default_factory=list)
    stops_motion: bool = False
    mega_bit: int | None = None  # bit in AgvStatus.fault_bits, if the Arduino reports it

    @property
    def fix_text(self) -> str:
        return " ".join(self.fix)


def _f(
    code: str,
    severity: Severity,
    category: FaultCategory,
    title: str,
    cause: str,
    fix: list[str],
    stops_motion: bool = False,
    mega_bit: int | None = None,
) -> FaultInfo:
    return FaultInfo(
        code=code,
        severity=severity,
        category=category,
        title=title,
        cause=cause,
        fix=fix,
        stops_motion=stops_motion,
        mega_bit=mega_bit,
    )


S, C = Severity, FaultCategory

FAULTS: tuple[FaultInfo, ...] = (
    # ---- Safety chain (Arduino Mega bits 0-5, 10)
    _f(
        "ESTOP-A",
        S.CRITICAL,
        C.SAFETY,
        "E-stop A pressed",
        "E-stop button A is pressed or its circuit is open; the motor contactor is open.",
        [
            "Make sure the area around the AGV is safe.",
            "Release E-stop A (twist to unlock).",
            "Clear faults, then enable motion from the UI.",
        ],
        stops_motion=True,
        mega_bit=0,
    ),
    _f(
        "ESTOP-B",
        S.CRITICAL,
        C.SAFETY,
        "E-stop B pressed",
        "E-stop button B is pressed or its circuit is open; the motor contactor is open.",
        [
            "Make sure the area around the AGV is safe.",
            "Release E-stop B (twist to unlock).",
            "Clear faults, then enable motion from the UI.",
        ],
        stops_motion=True,
        mega_bit=1,
    ),
    _f(
        "BUMPER",
        S.ERROR,
        C.SAFETY,
        "Bumper hit",
        "A corner bumper switch was pressed; the Arduino opened the contactor.",
        [
            "Remove the obstacle and check the AGV for damage.",
            "Check that the bumper springs back and the switch releases.",
            "Clear faults, then enable motion.",
        ],
        stops_motion=True,
        mega_bit=2,
    ),
    _f(
        "SONAR-STOP",
        S.ERROR,
        C.SAFETY,
        "Sonar stop",
        "An ultrasonic sensor saw something closer than the stop distance in the direction of travel.",
        [
            "Remove the obstacle.",
            "If nothing is there: clean the sonar and check its mounting angle and cable.",
            "Clear faults, then enable motion.",
        ],
        stops_motion=True,
        mega_bit=3,
    ),
    _f(
        "HEARTBEAT-LOST",
        S.CRITICAL,
        C.SAFETY,
        "Pi heartbeat lost",
        "The Arduino received no heartbeat from the Pi for 200 ms and opened the contactor (watchdog).",
        [
            "Check the USB cable between Pi and Arduino.",
            "Check that the robot software (Docker) is running on the Pi.",
            "Clear faults, then enable motion.",
        ],
        stops_motion=True,
        mega_bit=4,
    ),
    _f(
        "HOMING-FAILED",
        S.ERROR,
        C.DRIVE,
        "Steering homing failed",
        "A steering module did not find its homing sensor within the search range or time.",
        [
            "Check the inductive homing sensor (LED, distance to the target, cable).",
            "Check the steering belt and the stepper driver.",
            "Run homing again (engineer).",
        ],
        stops_motion=True,
        mega_bit=5,
    ),
    _f(
        "STEER-LIMIT",
        S.WARNING,
        C.DRIVE,
        "Steering limit reached",
        "A steering target was outside the configured range and was clamped.",
        ["Usually harmless. If frequent, check the steering limits in Tuning."],
        mega_bit=6,
    ),
    _f(
        "IMU-FAIL",
        S.ERROR,
        C.SENSORS,
        "IMU not responding",
        "The MPU9250 does not answer on I2C.",
        ["Check the IMU wiring (SDA/SCL, power).", "Restart the AGV software."],
        mega_bit=7,
    ),
    _f(
        "BATTERY-MON-FAIL",
        S.WARNING,
        C.POWER,
        "Battery monitor not responding",
        "The INA226 battery sensor does not answer on I2C; battery level is unknown.",
        ["Check the INA226 wiring.", "Charge the battery as a precaution."],
        mega_bit=8,
    ),
    _f(
        "BATTERY-LOW",
        S.WARNING,
        C.POWER,
        "Battery low",
        "Battery voltage is below the low threshold.",
        ["Send the AGV to a charger (missions do this automatically below the charge rule)."],
        mega_bit=9,
    ),
    _f(
        "BATTERY-CRITICAL",
        S.CRITICAL,
        C.POWER,
        "Battery critical",
        "Battery voltage is below the critical threshold; the contactor was opened to protect the LiPo packs.",
        [
            "Push the AGV to a charger or connect a charger.",
            "Clear faults once the voltage is back above the low threshold.",
        ],
        stops_motion=True,
        mega_bit=10,
    ),
    _f(
        "CONFIG-INVALID",
        S.ERROR,
        C.CONFIG,
        "Arduino configuration incomplete",
        "The Arduino has not received all required parameters (steps/deg, steering limits, home offsets, sonar angles).",
        ["Restart the AGV software so it sends the configuration.", "Check the AGV parameters in Tuning."],
        stops_motion=True,
        mega_bit=11,
    ),
    _f(
        "LINK-ERRORS",
        S.WARNING,
        C.NETWORK,
        "Serial link errors",
        "Many corrupted frames on the Pi <-> Arduino serial link.",
        [
            "Check / replace the USB cable and keep it away from motor cables.",
            "Use the 115200 baud fallback if it persists.",
        ],
        mega_bit=12,
    ),
    # ---- Software-level safety
    _f(
        "ESTOP-SOFT",
        S.CRITICAL,
        C.SAFETY,
        "Soft E-stop latched",
        "An operator, STOP ALL or the Esc key latched a soft E-stop.",
        [
            "Check why the AGV was stopped.",
            "An engineer or admin releases the E-stop in the UI; the AGV stays idle afterwards.",
        ],
        stops_motion=True,
    ),
    # ---- Pi-side hardware
    _f(
        "ARDUINO-LINK",
        S.CRITICAL,
        C.SENSORS,
        "Arduino link lost",
        "The Pi receives no data from the Arduino Mega.",
        [
            "Check the USB cable and the powered USB hub.",
            "Check the Arduino power supply.",
            "Restart the AGV software.",
        ],
        stops_motion=True,
    ),
    _f(
        "MOTOR-FAULT",
        S.ERROR,
        C.DRIVE,
        "Hub motor fault",
        "A hub motor reported a fault (over-current, over-temperature, encoder) or stopped answering on RS485.",
        ["Check the RS485 wiring and termination.", "Check the motor supply.", "Clear faults to retry."],
        stops_motion=True,
    ),
    _f(
        "LIDAR-FAIL",
        S.ERROR,
        C.SENSORS,
        "LiDAR not publishing",
        "No scans from the RPLIDAR.",
        [
            "Check the LiDAR USB cable and the powered USB hub.",
            "Make sure nothing blocks the spinning head.",
            "Restart the AGV software.",
        ],
        stops_motion=True,
    ),
    _f(
        "CAMERA-FAIL",
        S.WARNING,
        C.SENSORS,
        "Camera not delivering images",
        "A webcam stopped delivering frames; detections from it are missing.",
        ["Check the camera USB cable and the USB hub.", "Restart the AGV software."],
    ),
    _f(
        "HAILO-FAIL",
        S.WARNING,
        C.COMPUTE,
        "AI accelerator unavailable",
        "The Hailo AI HAT+ is not available; vision runs on the slower CPU fallback.",
        ["Check that the AI HAT+ is seated and /dev/hailo0 exists.", "Restart the Pi."],
    ),
    # ---- Navigation / missions
    _f(
        "LOCALIZATION-LOST",
        S.ERROR,
        C.NAVIGATION,
        "Localization lost",
        "The AGV does not know where it is on the map with enough confidence.",
        ["Drive the AGV manually to a known place and set its pose.", "Check that the right map is active."],
        stops_motion=True,
    ),
    _f(
        "NAV-GOAL-FAILED",
        S.WARNING,
        C.NAVIGATION,
        "Navigation goal failed",
        "The planner could not reach the goal (blocked path, goal in an obstacle).",
        ["Clear the path or choose another goal."],
    ),
    _f(
        "ROUTE-CHECKSUM",
        S.ERROR,
        C.CONFIG,
        "Route graph rejected (checksum)",
        "A published route graph did not match its checksum and was not loaded.",
        ["Publish the route graph again."],
    ),
    _f(
        "MISSION-CHECKSUM",
        S.ERROR,
        C.CONFIG,
        "Mission rejected (checksum)",
        "A published mission did not match its checksum and was not loaded.",
        ["Publish the mission again."],
    ),
    _f(
        "MAP-CHECKSUM",
        S.ERROR,
        C.CONFIG,
        "Map rejected (checksum)",
        "A published map did not match its checksum and was not loaded.",
        ["Publish the map again."],
    ),
    _f(
        "MISSION-SIGNAL-TIMEOUT",
        S.WARNING,
        C.MISSION,
        "Waiting for a signal too long",
        "A mission step has waited for its signal longer than its timeout; the AGV keeps waiting.",
        ["Give the signal (station button / UI) or cancel the mission."],
    ),
    _f(
        "DOCK-FAILED",
        S.WARNING,
        C.MISSION,
        "Docking failed",
        "The AGV could not dock at the charger (dock marker not seen, approach failed or retries used up).",
        [
            "Check that the dock marker plate is in place and not covered.",
            "Clear the area in front of the dock.",
            "Cancel or restart the mission once the dock is free.",
        ],
    ),
    _f(
        "CHARGE-FAILED",
        S.WARNING,
        C.MISSION,
        "Not charging",
        "The AGV is at the charger but the battery current shows no charging.",
        ["Check the charger power and its contacts.", "Clean the spring contacts on the dock and the AGV."],
    ),
    _f(
        "DETECTION-STOP",
        S.WARNING,
        C.MISSION,
        "Stopped for a detected object",
        "A detection rule holds the AGV: its camera sees an object of a stop class close in the rule's zone. It "
        "continues by itself once the object is gone.",
        [
            "Clear the way in front of the AGV.",
            "Check the detection rules in Settings if this happens too often.",
        ],
    ),
    _f(
        "DETECTION-ALARM",
        S.INFO,
        C.MISSION,
        "Detection rule alarm",
        "A detection rule with action alarm matches (an object of its class is close in its zone).",
        ["Check the area around the AGV."],
    ),
    # ---- Traffic
    _f(
        "TRAFFIC-BLOCKED",
        S.WARNING,
        C.TRAFFIC,
        "Blocked in a lane",
        "The AGV ahead has not moved for a long time in a lane without passing; the AGV tries to reroute.",
        ["Check the AGV ahead (fault, E-stop).", "Clear the lane."],
    ),
    _f(
        "TRAFFIC-UNKNOWN-PEER",
        S.WARNING,
        C.TRAFFIC,
        "Unknown AGV on the network",
        "A peer that is not in the site roster is broadcasting; it is respected but should be registered.",
        ["Register the AGV in Settings or remove it from the network."],
    ),
    # ---- Compute / network
    _f(
        "CPU-HOT",
        S.WARNING,
        C.COMPUTE,
        "Pi temperature high",
        "The Raspberry Pi is running hot and may throttle.",
        ["Check the Active Cooler fan and airflow.", "Reduce ambient temperature around the electronics."],
    ),
    _f(
        "DISK-FULL",
        S.WARNING,
        C.COMPUTE,
        "Pi storage almost full",
        "Logs or maps fill the Pi's storage.",
        ["Upload and clear logs (Diagnostics).", "Delete old maps on the AGV."],
    ),
    _f(
        "NETWORK-WEAK",
        S.INFO,
        C.NETWORK,
        "Weak Wi-Fi signal",
        "The Wi-Fi signal is weak; telemetry may lag. Traffic coordination waits at lock zones if peers go stale.",
        ["Check access point coverage on the route.", "Prefer wired Ethernet for docked AGVs."],
    ),
)

FAULTS_BY_CODE: dict[str, FaultInfo] = {f.code: f for f in FAULTS}
MEGA_FAULT_BITS: dict[int, str] = {f.mega_bit: f.code for f in FAULTS if f.mega_bit is not None}

UNKNOWN_FIX = "No entry in the fault library; check the AGV logs (Diagnostics > Logs)."


def lookup(code: str) -> FaultInfo | None:
    return FAULTS_BY_CODE.get(code)


def decode_fault_bits(bits: int) -> list[str]:
    """Codes for the Arduino fault bits set in `bits` (unknown bits become `MEGA-BIT-<n>`)."""
    out = []
    n = 0
    while bits >> n:
        if (bits >> n) & 1:
            out.append(MEGA_FAULT_BITS.get(n, f"MEGA-BIT-{n}"))
        n += 1
    return out


def encode_fault_codes(codes: list[str]) -> int:
    """Inverse of decode_fault_bits for codes the Arduino reports (others are ignored)."""
    bits = 0
    for c in codes:
        f = FAULTS_BY_CODE.get(c)
        if f is not None and f.mega_bit is not None:
            bits |= 1 << f.mega_bit
    return bits
