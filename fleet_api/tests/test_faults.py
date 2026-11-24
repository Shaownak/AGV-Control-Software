import re
from pathlib import Path

from fleet_api.faults import (
    FAULTS,
    FAULTS_BY_CODE,
    MEGA_FAULT_BITS,
    decode_fault_bits,
    encode_fault_codes,
    lookup,
)
from fleet_api.models import Severity

REPO = Path(__file__).resolve().parents[2]
FIRMWARE_SAFETY_H = REPO / "firmware" / "agv_mega" / "lib" / "fcs_logic" / "src" / "fcs_safety.h"


def test_codes_unique_and_complete() -> None:
    codes = [f.code for f in FAULTS]
    assert len(codes) == len(set(codes))
    for f in FAULTS:
        assert re.fullmatch(r"[A-Z0-9]+(-[A-Z0-9]+)*", f.code), f.code
        assert f.title and f.cause and f.fix, f.code
        if f.severity is Severity.CRITICAL:
            assert f.fix, f.code


def test_mega_bits_match_firmware() -> None:
    """The library's bit numbers must equal the FaultBit enum in the Arduino firmware."""
    text = FIRMWARE_SAFETY_H.read_text(encoding="utf-8")
    firmware = {name: int(bit) for name, bit in re.findall(r"kFault(\w+)\s*=\s*1UL\s*<<\s*(\d+)", text)}
    assert len(firmware) == len(MEGA_FAULT_BITS) == 13
    expected = {
        "EstopA": "ESTOP-A",
        "EstopB": "ESTOP-B",
        "Bumper": "BUMPER",
        "SonarStop": "SONAR-STOP",
        "HeartbeatLost": "HEARTBEAT-LOST",
        "HomingFailed": "HOMING-FAILED",
        "SteerLimit": "STEER-LIMIT",
        "Imu": "IMU-FAIL",
        "BatteryMon": "BATTERY-MON-FAIL",
        "BatteryLow": "BATTERY-LOW",
        "BatteryCritical": "BATTERY-CRITICAL",
        "ConfigInvalid": "CONFIG-INVALID",
        "LinkErrors": "LINK-ERRORS",
    }
    for fw_name, bit in firmware.items():
        assert MEGA_FAULT_BITS[bit] == expected[fw_name], fw_name


def test_decode_encode_roundtrip() -> None:
    assert decode_fault_bits(0) == []
    assert decode_fault_bits(0b101) == ["ESTOP-A", "BUMPER"]
    assert decode_fault_bits(1 << 20) == ["MEGA-BIT-20"]
    codes = ["BUMPER", "BATTERY-LOW", "ESTOP-SOFT"]  # ESTOP-SOFT is not an Arduino bit
    assert decode_fault_bits(encode_fault_codes(codes)) == ["BUMPER", "BATTERY-LOW"]


def test_lookup() -> None:
    f = lookup("HEARTBEAT-LOST")
    assert f is not None and f.stops_motion and f.mega_bit == 4
    assert lookup("NOPE") is None
    assert FAULTS_BY_CODE["BATTERY-LOW"].fix_text.startswith("Send the AGV")
