"""Default safety limits (CLAUDE.md hard safety rules 3, 5, 6).

These are defaults. Site configuration may lower them; nothing may raise them above
the configured values, and every motion path clamps against a `SafetyLimits` instance.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

DEFAULT_MAX_SPEED_M_S = 0.5
DEFAULT_MAX_ACCEL_M_S2 = 0.44
DEFAULT_MAX_YAW_RATE_RAD_S = 1.0
DEFAULT_MANUAL_MAX_SPEED_M_S = 0.3
DEFAULT_DEADMAN_TIMEOUT_S = 0.3
DEFAULT_CMD_TIMEOUT_MANUAL_S = 0.3
DEFAULT_CMD_TIMEOUT_AUTO_S = 0.5


@dataclass(frozen=True)
class SafetyLimits:
    max_speed_m_s: float = DEFAULT_MAX_SPEED_M_S
    max_accel_m_s2: float = DEFAULT_MAX_ACCEL_M_S2
    max_yaw_rate_rad_s: float = DEFAULT_MAX_YAW_RATE_RAD_S
    manual_max_speed_m_s: float = DEFAULT_MANUAL_MAX_SPEED_M_S
    deadman_timeout_s: float = DEFAULT_DEADMAN_TIMEOUT_S
    cmd_timeout_manual_s: float = DEFAULT_CMD_TIMEOUT_MANUAL_S
    cmd_timeout_auto_s: float = DEFAULT_CMD_TIMEOUT_AUTO_S

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a positive finite number, got {value}")
        if self.manual_max_speed_m_s > self.max_speed_m_s:
            raise ValueError("manual_max_speed_m_s must not exceed max_speed_m_s")


def clamp_velocity(
    vx: float, vy: float, wz: float, max_speed_m_s: float, max_yaw_rate_rad_s: float
) -> tuple[float, float, float]:
    """Scale (vx, vy) so |v| <= max_speed, clamp wz. Non-finite inputs become zero."""
    if not (math.isfinite(vx) and math.isfinite(vy) and math.isfinite(wz)):
        return 0.0, 0.0, 0.0
    speed = math.hypot(vx, vy)
    if speed > max_speed_m_s > 0:
        scale = max_speed_m_s / speed
        vx, vy = vx * scale, vy * scale
    wz = max(-max_yaw_rate_rad_s, min(max_yaw_rate_rad_s, wz))
    return vx, vy, wz
