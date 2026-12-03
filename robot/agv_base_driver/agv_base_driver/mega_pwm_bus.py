"""Test bot wheels (docs/testbot.md): the two drive sides of a skid-steer bot, driven open loop by the Mega's
IBT-2 (BTS7960) H-bridges through WHEEL_DUTY frames (firmware env:testbot).

`MegaPwmBus` implements `HubMotorBus`, so `BaseDriver` drives it exactly like the AGV's hub motors. There are
no encoders: the reported wheel speed is the speed the applied duty is expected to give (`full_duty_rpm`), so
odometry is dead reckoning from the command. Calibrate `full_duty_rpm` on the floor (docs/testbot.md).
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from .hub_motor_bus import MotorFault, MotorFeedback
from .protocol import MAX_DUTY_PERMILLE


@dataclass(frozen=True)
class PwmParams:
    full_duty_rpm: float = 100.0  # TODO(hardware): wheel rpm at 100 % duty on the 12 V battery (calibrate)
    max_duty: float = 0.6  # |duty| never exceeds this (0..1), whatever the speed command
    min_duty: float = 0.0  # duty a non-zero command starts from (geared-motor deadband), 0 = linear
    motor_count: int = 2

    def __post_init__(self) -> None:
        if not (math.isfinite(self.full_duty_rpm) and 0 < self.full_duty_rpm <= 2000):
            raise ValueError("full_duty_rpm must be in (0, 2000]")
        if not 0 < self.max_duty <= 1:
            raise ValueError("max_duty must be in (0, 1]")
        if not 0 <= self.min_duty < self.max_duty:
            raise ValueError("min_duty must be in [0, max_duty)")


class DutySink(Protocol):
    """What the bus needs from the Mega link (ArduinoLink.set_wheel_duty)."""

    def set_wheel_duty(self, duty_permille: tuple[int, int]) -> None: ...


MIN_FRACTION = 1e-4  # commands below this fraction of full speed count as zero


def rpm_to_duty(rpm: float, p: PwmParams) -> float:
    """Signed duty (-max_duty..max_duty) for a wheel speed."""
    if not math.isfinite(rpm):
        return 0.0
    frac = abs(rpm) / p.full_duty_rpm
    if frac < MIN_FRACTION:
        return 0.0
    mag = min(p.max_duty, p.min_duty + (1.0 - p.min_duty) * frac)
    return math.copysign(mag, rpm)


def duty_to_rpm(duty: float, p: PwmParams) -> float:
    """Expected wheel speed for an applied duty (inverse of rpm_to_duty)."""
    if duty == 0.0:
        return 0.0
    frac = max(0.0, (abs(duty) - p.min_duty) / (1.0 - p.min_duty))
    return math.copysign(frac * p.full_duty_rpm, duty)


class MegaPwmBus:
    def __init__(self, sink: DutySink, params: PwmParams | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.p = params or PwmParams()
        self._sink = sink
        self._clock = clock
        n = self.p.motor_count
        self._enabled = [False] * n
        self._duty = [0.0] * n
        self._pos = [0.0] * n
        self._last = clock()

    def _check(self, motor_id: int) -> None:
        if not 0 <= motor_id < self.p.motor_count:
            raise ValueError(f"motor_id {motor_id} out of range")

    def _push(self) -> None:
        self._sink.set_wheel_duty(tuple(  # type: ignore[arg-type]
            max(-MAX_DUTY_PERMILLE, min(MAX_DUTY_PERMILLE, round(d * MAX_DUTY_PERMILLE))) for d in self._duty))

    def _advance(self) -> None:
        now = self._clock()
        dt = max(0.0, now - self._last)
        self._last = now
        for i, d in enumerate(self._duty):
            self._pos[i] += duty_to_rpm(d, self.p) / 60.0 * dt

    def open(self) -> None:
        self._last = self._clock()

    def close(self) -> None:
        self._duty = [0.0] * self.p.motor_count
        self._push()

    def enable(self, motor_id: int) -> None:
        self._check(motor_id)
        self._enabled[motor_id] = True

    def disable(self, motor_id: int) -> None:
        self._check(motor_id)
        self._advance()
        self._enabled[motor_id] = False
        self._duty[motor_id] = 0.0
        self._push()

    def set_speed(self, motor_id: int, rpm: float) -> None:
        self._check(motor_id)
        self._advance()
        self._duty[motor_id] = rpm_to_duty(rpm, self.p) if self._enabled[motor_id] else 0.0
        self._push()

    def duty(self, motor_id: int) -> float:
        return self._duty[motor_id]

    def get_feedback(self, motor_id: int) -> MotorFeedback:
        self._check(motor_id)
        self._advance()
        return MotorFeedback(duty_to_rpm(self._duty[motor_id], self.p), self._pos[motor_id], 0.0,
                             MotorFault.NONE, self._clock())
