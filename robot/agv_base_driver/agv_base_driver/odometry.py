"""Wheel odometry from measured module states (steering angle from the Mega, wheel speed from the hub motors).

robot_localization fuses this with the IMU; the pose here is only the raw dead-reckoning estimate.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .swerve import ModuleState, SwerveGeometry, forward, wrap

MAX_ODOM_DT_S = 0.2  # larger gaps are skipped rather than integrated (stale data would jump the pose)


@dataclass(frozen=True)
class OdomState:
    x_m: float
    y_m: float
    yaw_rad: float
    vx_m_s: float  # body frame
    vy_m_s: float
    wz_rad_s: float


class Odometry:
    def __init__(self, geometry: SwerveGeometry, linear_scale: float = 1.0, angular_scale: float = 1.0) -> None:
        self.g = geometry
        # Calibration (fleet_api.params odometry.*): true / measured, from the odometry wizards.
        self.linear_scale = linear_scale
        self.angular_scale = angular_scale
        self.reset()

    def reset(self, x_m: float = 0.0, y_m: float = 0.0, yaw_rad: float = 0.0) -> None:
        self._x, self._y, self._yaw = x_m, y_m, yaw_rad
        self._v = (0.0, 0.0, 0.0)

    def update(self, modules: tuple[ModuleState, ModuleState], dt_s: float) -> OdomState:
        vx, vy, wz = forward(modules, self.g)
        vx, vy, wz = vx * self.linear_scale, vy * self.linear_scale, wz * self.angular_scale
        if 0.0 < dt_s <= MAX_ODOM_DT_S:
            mid = self._yaw + wz * dt_s / 2.0  # midpoint heading
            c, s = math.cos(mid), math.sin(mid)
            self._x += (vx * c - vy * s) * dt_s
            self._y += (vx * s + vy * c) * dt_s
            self._yaw = wrap(self._yaw + wz * dt_s)
        self._v = (vx, vy, wz)
        return self.state

    @property
    def state(self) -> OdomState:
        return OdomState(self._x, self._y, self._yaw, *self._v)
