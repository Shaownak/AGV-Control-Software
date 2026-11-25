"""Two-module swerve kinematics (pure Python, no ROS).

Geometry: the two steered hub wheels sit at the side midpoints of the chassis, module 0 (left) at
(0, +track/2) and module 1 (right) at (0, -track/2) in base_link (x forward, y left). Steering angle 0 =
wheel rolling forward; positive = counter-clockwise. Speeds are wheel surface speeds in m/s, signed.

Inverse kinematics picks, per module, between the direct solution and the "flipped" one (angle +- 180 deg,
reversed wheel) the one that is reachable within the steering limits (hub-motor cable) and needs the least
steering movement from the current angle. At (near) zero speed a module keeps its current angle instead of
snapping to 0.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

TWO_PI = 2.0 * math.pi
MIN_SPEED_FOR_ANGLE_M_S = 1e-4


def wrap(angle: float) -> float:
    """Wrap to (-pi, pi]."""
    a = math.remainder(angle, TWO_PI)
    return math.pi if a == -math.pi else a


@dataclass(frozen=True)
class SwerveGeometry:
    track_m: float = 0.40  # TODO(hardware): measured distance between the two steering axes
    wheel_diameter_m: float = 0.102
    steer_min_rad: float = -math.pi / 2  # TODO(hardware): cable-limited range, measured on the AGV
    steer_max_rad: float = math.pi / 2

    def __post_init__(self) -> None:
        if not (self.track_m > 0 and self.wheel_diameter_m > 0):
            raise ValueError("track_m and wheel_diameter_m must be > 0")
        if not self.steer_min_rad < 0 < self.steer_max_rad:
            raise ValueError("steering range must contain 0")

    @property
    def module_y(self) -> tuple[float, float]:
        return self.track_m / 2.0, -self.track_m / 2.0

    def speed_to_rpm(self, speed_m_s: float) -> float:
        return speed_m_s * 60.0 / (math.pi * self.wheel_diameter_m)

    def rpm_to_speed(self, rpm: float) -> float:
        return rpm * math.pi * self.wheel_diameter_m / 60.0


@dataclass(frozen=True)
class ModuleState:
    angle_rad: float
    speed_m_s: float


@dataclass(frozen=True)
class IkResult:
    modules: tuple[ModuleState, ModuleState]
    reachable: bool  # False if a module could not reach its direction within the steering limits


def _module_velocity(vx: float, vy: float, wz: float, y: float) -> tuple[float, float]:
    # Module at (0, y): v = v_body + wz x r = (vx - wz*y, vy + wz*0)
    return vx - wz * y, vy


def _pick(direct_angle: float, speed: float, current: float, g: SwerveGeometry) -> tuple[ModuleState, bool]:
    candidates = [(wrap(direct_angle), speed), (wrap(direct_angle + math.pi), -speed)]
    reachable = [c for c in candidates if g.steer_min_rad - 1e-9 <= c[0] <= g.steer_max_rad + 1e-9]
    if not reachable:
        # Direction outside the steering range (only possible with ranges below +-90 deg): clamp and stop.
        a = min(max(candidates[0][0], g.steer_min_rad), g.steer_max_rad)
        return ModuleState(a, 0.0), False
    best = min(reachable, key=lambda c: abs(c[0] - current))
    return ModuleState(best[0], best[1]), True


def inverse(vx: float, vy: float, wz: float, current: tuple[float, float], g: SwerveGeometry) -> IkResult:
    """Body velocity (m/s, m/s, rad/s) -> steering angle + wheel speed per module."""
    out: list[ModuleState] = []
    ok = True
    for y, cur in zip(g.module_y, current, strict=True):
        mvx, mvy = _module_velocity(vx, vy, wz, y)
        speed = math.hypot(mvx, mvy)
        if speed < MIN_SPEED_FOR_ANGLE_M_S:
            out.append(ModuleState(cur, 0.0))  # hold the steering angle when not moving
            continue
        state, reachable = _pick(math.atan2(mvy, mvx), speed, cur, g)
        ok = ok and reachable
        out.append(state)
    return IkResult((out[0], out[1]), ok)


def forward(modules: tuple[ModuleState, ModuleState], g: SwerveGeometry) -> tuple[float, float, float]:
    """Measured module states -> body velocity (least squares over the two modules)."""
    (yl, yr) = g.module_y
    lx = modules[0].speed_m_s * math.cos(modules[0].angle_rad)
    ly = modules[0].speed_m_s * math.sin(modules[0].angle_rad)
    rx = modules[1].speed_m_s * math.cos(modules[1].angle_rad)
    ry = modules[1].speed_m_s * math.sin(modules[1].angle_rad)
    vx = (lx + rx) / 2.0
    vy = (ly + ry) / 2.0
    wz = (rx - lx) / (yl - yr)  # v_x,i = vx - wz*y_i
    return vx, vy, wz


def rate_limit(current: float, target: float, max_rate_rad_s: float, dt: float) -> float:
    step = max_rate_rad_s * dt
    return current + max(-step, min(step, target - current))


def alignment_scale(current: tuple[float, float], target: tuple[ModuleState, ModuleState]) -> float:
    """Common speed factor while the wheels are still turning toward their targets: cos of the worst
    steering error, 0 beyond 90 deg. Scaling both modules equally keeps the motion direction."""
    worst = max(abs(c - t.angle_rad) for c, t in zip(current, target, strict=True))
    if worst >= math.pi / 2 - 1e-9:
        return 0.0  # exact zero: cos(pi/2) is ~6e-17 in floating point
    return math.cos(worst)
