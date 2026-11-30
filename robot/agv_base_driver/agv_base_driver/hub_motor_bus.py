"""Hub motor bus interface (docs/hub_motor_bus.md), the mock used in simulation, and the M0601 stub.

TODO(hardware): the M0601 RS485 command protocol is unknown (blocker in progress.md). Everything else in the
driver talks to `HubMotorBus` only, so the real implementation slots in without other changes.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass
from enum import IntFlag
from typing import Protocol


class MotorFault(IntFlag):
    NONE = 0
    OVERCURRENT = 1
    OVERVOLTAGE = 2
    UNDERVOLTAGE = 4
    OVERTEMP = 8
    ENCODER = 16
    STALL = 32
    COMM_TIMEOUT = 64
    UNKNOWN = 128


@dataclass(frozen=True)
class MotorFeedback:
    speed_rpm: float  # signed, + = wheel forward in the module frame
    position_rev: float  # accumulated wheel revolutions
    current_a: float
    faults: MotorFault
    stamp_s: float  # monotonic time of the reading


@dataclass(frozen=True)
class BusParams:
    max_rpm: float = 115.0  # M0601 rated speed; the velocity limit (0.5 m/s ~ 94 rpm) is lower
    invert: tuple[bool, bool] = (False, True)  # TODO(hardware): confirm mounting direction per module
    motor_count: int = 2

    def __post_init__(self) -> None:
        if not 0 < self.max_rpm <= 115.0:
            raise ValueError("max_rpm must be in (0, 115]")


class HubMotorBus(Protocol):
    def open(self) -> None: ...
    def close(self) -> None: ...
    def enable(self, motor_id: int) -> None: ...
    def disable(self, motor_id: int) -> None: ...
    def set_speed(self, motor_id: int, rpm: float) -> None: ...
    def get_feedback(self, motor_id: int) -> MotorFeedback: ...


def clamp_rpm(rpm: float, max_rpm: float) -> float:
    if not math.isfinite(rpm):
        return 0.0
    return max(-max_rpm, min(max_rpm, rpm))


MIN_SIM_KP = 0.1  # below this the simulated motor would barely move


class MockHubMotorBus:
    """First-order speed model per motor with position integration and fault injection."""

    def __init__(self, params: BusParams | None = None, tau_s: float = 0.15, comm_drop_rate: float = 0.0,
                 seed: int = 0, clock: object = time.monotonic) -> None:
        self.p = params or BusParams()
        self.tau_s = tau_s
        self.comm_drop_rate = comm_drop_rate
        self._rng = random.Random(seed)
        self._clock = clock
        n = self.p.motor_count
        self._open = False
        self._enabled = [False] * n
        self._target = [0.0] * n
        self._speed = [0.0] * n
        self._pos = [0.0] * n
        self._faults = [MotorFault.NONE] * n
        self._last = [0.0] * n
        self.kp = 1.0  # speed loop gain: the simulated response time is tau_s / kp (drive.speed_kp)
        self.encoder_scale = 1.0  # simulated encoder error: reported speed = true speed * encoder_scale

    def set_gains(self, kp: float, ki: float) -> None:
        """Speed loop gains (fleet_api.params drive.speed_kp / speed_ki). The mock models kp only."""
        if not (math.isfinite(kp) and kp >= 0 and math.isfinite(ki) and ki >= 0):
            raise ValueError("gains must be finite and >= 0")
        self.kp = kp

    def true_speed_rpm(self, motor_id: int) -> float:
        return self._speed[motor_id]

    def _now(self) -> float:
        return float(self._clock())  # type: ignore[operator]

    def _check(self, motor_id: int) -> None:
        if not self._open:
            raise RuntimeError("bus not open")
        if not 0 <= motor_id < self.p.motor_count:
            raise ValueError(f"motor_id {motor_id} out of range")

    def open(self) -> None:
        self._open = True
        now = self._now()
        self._last = [now] * self.p.motor_count

    def close(self) -> None:
        for i in range(self.p.motor_count):
            self._target[i] = 0.0
            self._enabled[i] = False
        self._open = False

    def enable(self, motor_id: int) -> None:
        self._check(motor_id)
        self._enabled[motor_id] = True

    def disable(self, motor_id: int) -> None:
        self._check(motor_id)
        self._enabled[motor_id] = False
        self._target[motor_id] = 0.0

    def set_speed(self, motor_id: int, rpm: float) -> None:
        self._check(motor_id)
        self._target[motor_id] = clamp_rpm(rpm, self.p.max_rpm) if self._enabled[motor_id] else 0.0

    def inject_fault(self, motor_id: int, fault: MotorFault) -> None:
        self._faults[motor_id] |= fault

    def clear_faults(self, motor_id: int) -> None:
        self._faults[motor_id] = MotorFault.NONE

    def _advance(self, motor_id: int) -> None:
        now = self._now()
        dt = max(0.0, now - self._last[motor_id])
        self._last[motor_id] = now
        target = 0.0 if self._faults[motor_id] & ~MotorFault.COMM_TIMEOUT else self._target[motor_id]
        tau = self.tau_s / max(self.kp, MIN_SIM_KP)
        alpha = 1.0 - math.exp(-dt / tau) if tau > 0 else 1.0
        prev = self._speed[motor_id]
        self._speed[motor_id] = prev + alpha * (target - prev)
        self._pos[motor_id] += (prev + self._speed[motor_id]) / 2.0 * dt / 60.0

    def get_feedback(self, motor_id: int) -> MotorFeedback:
        self._check(motor_id)
        self._advance(motor_id)
        faults = self._faults[motor_id]
        if self.comm_drop_rate and self._rng.random() < self.comm_drop_rate:
            faults |= MotorFault.COMM_TIMEOUT
        current = 0.3 + 0.01 * abs(self._speed[motor_id])
        return MotorFeedback(self._speed[motor_id] * self.encoder_scale, self._pos[motor_id] * self.encoder_scale,
                             current, faults, self._now())


class M0601Bus:
    """Real bus over the USB-RS485 adapter. TODO(hardware): needs the M0601 protocol document."""

    def __init__(self, port: str = "/dev/agv_rs485", baud: int = 0, params: BusParams | None = None) -> None:
        self.port = port
        self.baud = baud  # TODO(hardware)
        self.p = params or BusParams()

    def _missing(self) -> NotImplementedError:
        return NotImplementedError(
            "M0601 RS485 protocol not implemented yet (TODO(hardware): protocol document from the motor vendor)"
        )

    def open(self) -> None:
        raise self._missing()

    def set_gains(self, kp: float, ki: float) -> None:
        raise self._missing()  # TODO(hardware): whether and how the M0601 takes speed loop gains

    def close(self) -> None:
        return None

    def enable(self, motor_id: int) -> None:
        raise self._missing()

    def disable(self, motor_id: int) -> None:
        raise self._missing()

    def set_speed(self, motor_id: int, rpm: float) -> None:
        raise self._missing()

    def get_feedback(self, motor_id: int) -> MotorFeedback:
        raise self._missing()
