"""Gazebo hardware layer (no ROS imports): the base driver runs unchanged against a physics simulation.

- `GazeboMega` is the simulated Mega (handshake, config, contactor rules, heartbeat watchdog, E-stop logic from
  MockArduino) whose steering is physical: the stepper set-point follows the target at steer_max_rate (like the
  real AccelStepper profile) and is sent to a Gazebo joint position controller; the reported angle is the
  joint angle measured by Gazebo.
- `GazeboHubMotorBus` turns wheel rpm into Gazebo wheel-joint velocity commands and reads the joint velocity
  back as feedback. With the contactor open the motors have no power: the command is zero (`wheel_commands`).

`node.py` moves the numbers between these objects and the Gazebo bridge topics every cycle.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable

from .hub_motor_bus import BusParams, MotorFault, MotorFeedback, clamp_rpm
from .mock_arduino import MockArduino

CDEG_PER_RAD = 18000.0 / math.pi
RPM_TO_RAD_S = 2.0 * math.pi / 60.0
GAZEBO_HOMING_TIME_S = 0.5  # joints start at 0 in the model: homing only has to settle


class GazeboMega(MockArduino):
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__(clock=clock)
        self.setpoint_cdeg = [0.0, 0.0]  # stepper position command (sent to Gazebo)

    def set_measured(self, left_rad: float, right_rad: float) -> None:
        """Joint angles from Gazebo (module 0 = left, 1 = right)."""
        self.angle_cdeg = [left_rad * CDEG_PER_RAD, right_rad * CDEG_PER_RAD]

    def _drive_steering(self, dt: float, enabled: bool) -> None:
        if not enabled:
            return  # steppers disabled / holding: the set-point stays where it is
        max_step = self.config[4] * dt
        for i in range(2):
            err = self.target_cdeg[i] - self.setpoint_cdeg[i]
            self.setpoint_cdeg[i] += math.copysign(min(abs(err), max_step), err)

    def steering_command_rad(self) -> tuple[float, float]:
        return self.setpoint_cdeg[0] / CDEG_PER_RAD, self.setpoint_cdeg[1] / CDEG_PER_RAD


class GazeboHubMotorBus:
    """HubMotorBus for Gazebo wheel joints (positive joint velocity = wheel rolling forward in its module)."""

    def __init__(self, mega: GazeboMega, params: BusParams | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.mega = mega
        self.p = params or BusParams()
        self._clock = clock
        self._open = False
        self._enabled = [False] * self.p.motor_count
        self._target_rpm = [0.0] * self.p.motor_count
        self._joint_rad_s = [0.0] * self.p.motor_count

    def _check(self, motor_id: int) -> None:
        if not self._open:
            raise RuntimeError("bus not open")
        if not 0 <= motor_id < self.p.motor_count:
            raise ValueError(f"motor_id {motor_id} out of range")

    def _sign(self, motor_id: int) -> float:
        return -1.0 if self.p.invert[motor_id] else 1.0  # motor frame -> wheel-forward frame

    def open(self) -> None:
        self._open = True

    def close(self) -> None:
        self._target_rpm = [0.0] * self.p.motor_count
        self._enabled = [False] * self.p.motor_count
        self._open = False

    def enable(self, motor_id: int) -> None:
        self._check(motor_id)
        self._enabled[motor_id] = True

    def disable(self, motor_id: int) -> None:
        self._check(motor_id)
        self._enabled[motor_id] = False
        self._target_rpm[motor_id] = 0.0

    def set_speed(self, motor_id: int, rpm: float) -> None:
        self._check(motor_id)
        self._target_rpm[motor_id] = clamp_rpm(rpm, self.p.max_rpm) if self._enabled[motor_id] else 0.0

    def set_measured(self, left_rad_s: float, right_rad_s: float) -> None:
        self._joint_rad_s = [left_rad_s, right_rad_s]

    def get_feedback(self, motor_id: int) -> MotorFeedback:
        self._check(motor_id)
        rpm = self._joint_rad_s[motor_id] / RPM_TO_RAD_S * self._sign(motor_id)
        return MotorFeedback(rpm, 0.0, 0.3 + 0.01 * abs(rpm), MotorFault.NONE, self._clock())

    def wheel_commands(self) -> tuple[float, float]:
        """Joint velocity commands (rad/s, wheel-forward positive). Zero while the contactor is open."""
        if not self.mega.contactor:
            return 0.0, 0.0
        cmd = [self._target_rpm[i] * self._sign(i) * RPM_TO_RAD_S for i in range(2)]
        return cmd[0], cmd[1]
