"""Mega configuration keys (docs/serial_protocol.md section 5), mirrored from
firmware/agv_mega/lib/fcs_logic/src/fcs_config.cpp. A test checks the key list against the firmware source.

TODO(hardware): required keys (R) have placeholder defaults; the site config must provide measured values.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .protocol import crc16_ccitt

STATUS_OK = 0
STATUS_UNKNOWN_KEY = 1
STATUS_OUT_OF_RANGE = 2
STATUS_LOCKED = 3


@dataclass(frozen=True)
class ConfigEntry:
    key: int
    name: str
    min: int
    max: int
    default: int
    required: bool
    locked_when_enabled: bool


_SONAR_DEFAULTS = (0, 4500, 9000, 13500, 18000, 22500, 27000, 31500)

ENTRIES: tuple[ConfigEntry, ...] = (
    ConfigEntry(1, "steps_per_deg_x1000", 1000, 1_000_000, 17778, True, True),
    ConfigEntry(2, "steer_min_cdeg", -18000, 0, -9000, True, True),
    ConfigEntry(3, "steer_max_cdeg", 0, 18000, 9000, True, True),
    ConfigEntry(4, "steer_max_rate_cdeg_s", 100, 72000, 18000, False, False),
    ConfigEntry(5, "steer_max_accel_cdeg_s2", 100, 360000, 36000, False, False),
    ConfigEntry(6, "home_offset_cdeg_0", -18000, 18000, 0, True, True),
    ConfigEntry(7, "home_offset_cdeg_1", -18000, 18000, 0, True, True),
    ConfigEntry(8, "sonar_stop_mm", 50, 2000, 250, False, False),
    ConfigEntry(9, "moving_threshold_mm_s", 1, 200, 20, False, False),
    ConfigEntry(10, "battery_low_mv", 10000, 17000, 14000, False, False),
    ConfigEntry(11, "battery_critical_mv", 10000, 17000, 13200, False, False),
    ConfigEntry(12, "home_timeout_ms", 1000, 60000, 15000, False, False),
    ConfigEntry(13, "sonar_max_range_mm", 500, 4000, 4000, False, False),
    ConfigEntry(14, "sonar_cone_cdeg", 1000, 18000, 6000, False, False),
    ConfigEntry(15, "battery_hysteresis_mv", 0, 2000, 200, False, False),
    ConfigEntry(16, "spin_radius_mm", 50, 1000, 375, False, False),
    ConfigEntry(17, "home_speed_cdeg_s", 100, 18000, 3000, False, True),
    ConfigEntry(18, "home_step_cdeg", 100, 9000, 1000, False, True),
    ConfigEntry(19, "home_search_cdeg", 500, 18000, 9000, False, True),
    *(ConfigEntry(20 + i, f"sonar_angle_cdeg_{i}", 0, 35999, d, True, False) for i, d in enumerate(_SONAR_DEFAULTS)),
)

BY_NAME: dict[str, ConfigEntry] = {e.name: e for e in ENTRIES}
BY_KEY: dict[int, ConfigEntry] = {e.key: e for e in ENTRIES}


def resolve(overrides: Mapping[str, int]) -> dict[int, int]:
    """Defaults updated with named overrides; raises ValueError on unknown names, ranges or cross-key rules."""
    values = {e.key: e.default for e in ENTRIES}
    for name, value in overrides.items():
        entry = BY_NAME.get(name)
        if entry is None:
            raise ValueError(f"unknown Mega config key {name!r}")
        if not entry.min <= int(value) <= entry.max:
            raise ValueError(f"{name}={value} outside [{entry.min}, {entry.max}]")
        values[entry.key] = int(value)
    if values[BY_NAME["steer_min_cdeg"].key] >= values[BY_NAME["steer_max_cdeg"].key]:
        raise ValueError("steer_min_cdeg must be below steer_max_cdeg")
    if values[BY_NAME["battery_critical_mv"].key] >= values[BY_NAME["battery_low_mv"].key]:
        raise ValueError("battery_critical_mv must be below battery_low_mv")
    return values


def config_crc(values: Mapping[int, int]) -> int:
    """Same chained CRC as ConfigStore::crc(): key byte + value i32 LE per entry, in table order."""
    crc = 0xFFFF
    for e in ENTRIES:
        v = values[e.key] & 0xFFFFFFFF
        crc = crc16_ccitt(bytes([e.key]) + v.to_bytes(4, "little"), crc)
    return crc
