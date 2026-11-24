"""Two-module swerve kinematics used by the simulator (the real one lives in agv_base_driver)."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class ModuleCommand:
    angle_rad: float  # steering angle, 0 = straight ahead, within (-pi/2, pi/2]
    speed_m_s: float  # signed wheel surface speed


def wrap_angle(angle: float) -> float:
    wrapped = math.remainder(angle, 2.0 * math.pi)
    return math.pi if wrapped == -math.pi else wrapped


def module_ik(vx: float, vy: float, wz: float, px: float, py: float) -> ModuleCommand:
    """Inverse kinematics for one module at (px, py) in base_link.

    Uses the wheel flip: angles beyond +-90 deg are mirrored and the wheel runs backwards.
    """
    mvx = vx - wz * py
    mvy = vy + wz * px
    speed = math.hypot(mvx, mvy)
    if speed < 1e-9:
        return ModuleCommand(0.0, 0.0)
    angle = math.atan2(mvy, mvx)
    if angle > math.pi / 2:
        angle -= math.pi
        speed = -speed
    elif angle <= -math.pi / 2:
        angle += math.pi
        speed = -speed
    return ModuleCommand(angle, speed)


def swerve_ik(vx: float, vy: float, wz: float, track_m: float) -> tuple[ModuleCommand, ModuleCommand]:
    """Modules at the side midpoints: left (0, +track/2), right (0, -track/2)."""
    half = track_m / 2.0
    return module_ik(vx, vy, wz, 0.0, half), module_ik(vx, vy, wz, 0.0, -half)


def approach(current: float, target: float, max_step: float) -> float:
    if target > current:
        return min(target, current + max_step)
    return max(target, current - max_step)


def limit_accel(
    v: tuple[float, float, float],
    target: tuple[float, float, float],
    max_accel_m_s2: float,
    max_yaw_accel_rad_s2: float,
    dt: float,
) -> tuple[float, float, float]:
    """Move the body velocity toward target with a bounded linear acceleration (vector) and yaw accel."""
    dvx, dvy = target[0] - v[0], target[1] - v[1]
    dv = math.hypot(dvx, dvy)
    max_dv = max_accel_m_s2 * dt
    if dv > max_dv > 0:
        dvx, dvy = dvx * max_dv / dv, dvy * max_dv / dv
    wz = approach(v[2], target[2], max_yaw_accel_rad_s2 * dt)
    return v[0] + dvx, v[1] + dvy, wz


def integrate_pose(
    x: float, y: float, theta: float, vx: float, vy: float, wz: float, dt: float
) -> tuple[float, float, float]:
    """Integrate a body-frame velocity in the map frame (midpoint heading)."""
    mid = theta + wz * dt / 2.0
    c, s = math.cos(mid), math.sin(mid)
    return x + (c * vx - s * vy) * dt, y + (s * vx + c * vy) * dt, wrap_angle(theta + wz * dt)
