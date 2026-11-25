"""BaseDriver: one control cycle of the base (Mega link + hub motors + DriverCore + odometry). No ROS here;
`node.py` wraps it. `step(now)` is meant to run at `loop_rate_hz` (default 50 Hz).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .arduino_link import ArduinoLink
from .core import CoreOutput, DriverCore, Source, modules_from
from .hub_motor_bus import BusParams, HubMotorBus, MotorFault, MotorFeedback
from .odometry import Odometry, OdomState
from .protocol import HOMED

CDEG_PER_RAD = 18000.0 / math.pi


@dataclass(frozen=True)
class BaseSnapshot:
    stamp_s: float
    output: CoreOutput
    odom: OdomState
    steer_measured_rad: tuple[float, float]
    wheel_speed_measured_m_s: tuple[float, float]
    motor_faults: tuple[MotorFault, MotorFault]
    motion_allowed: bool
    blocked_reason: str  # why motion is not allowed ("" when allowed)


class BaseDriver:
    def __init__(self, core: DriverCore, link: ArduinoLink, bus: HubMotorBus, bus_params: BusParams) -> None:
        self.core = core
        self.link = link
        self.bus = bus
        self.bus_p = bus_params
        self.odom = Odometry(core.p.geometry)
        self.agv_state = 0
        self._enabled_motors = False
        self._last_steer = (0.0, 0.0)
        self._last_now: float | None = None
        self.bus.open()

    # ---- inputs ----------------------------------------------------------------------------------
    def command(self, vx: float, vy: float, wz: float, manual: bool, now_s: float) -> None:
        self.core.command(vx, vy, wz, Source.MANUAL if manual else Source.AUTO, now_s)

    def soft_stop(self) -> None:
        """Drop all commands and the contactor request (the agent latches the soft E-stop itself)."""
        self.core.stop()
        self.link.request_enable(False)

    # ---- helpers ---------------------------------------------------------------------------------
    def _feedback(self) -> tuple[MotorFeedback, MotorFeedback]:
        fb = [self.bus.get_feedback(i) for i in range(2)]
        return fb[0], fb[1]

    def _wheel_speed(self, i: int, fb: MotorFeedback) -> float:
        rpm = -fb.speed_rpm if self.bus_p.invert[i] else fb.speed_rpm
        return self.core.p.geometry.rpm_to_speed(rpm)

    def _blocked(self, now: float, faults: tuple[MotorFault, MotorFault]) -> str:
        st = self.link.status
        if not self.link.ready:
            return f"mega link {self.link.state.value}"
        if st is None or not self.link.status_fresh(now):
            return "no mega status"
        if tuple(st.homing_state) != (HOMED, HOMED):
            return "steering not homed"
        if not st.contactor_closed:
            return "contactor open"
        if any(f & ~MotorFault.COMM_TIMEOUT for f in faults):
            return "hub motor fault"
        return ""

    # ---- cycle -----------------------------------------------------------------------------------
    def step(self, now_s: float) -> BaseSnapshot:
        self.link.poll(now_s)
        fb = self._feedback()
        faults = (fb[0].faults, fb[1].faults)
        st = self.link.status
        if st is not None and self.link.status_fresh(now_s):
            self._last_steer = (st.steer_angle_cdeg[0] / CDEG_PER_RAD, st.steer_angle_cdeg[1] / CDEG_PER_RAD)
        steer = self._last_steer
        wheels = (self._wheel_speed(0, fb[0]), self._wheel_speed(1, fb[1]))

        reason = self._blocked(now_s, faults)
        allowed = reason == ""
        out = self.core.update(now_s, steer, allowed)

        if allowed and not self._enabled_motors:
            for i in range(2):
                self.bus.enable(i)
            self._enabled_motors = True
        for i in range(2):
            rpm = self.core.p.geometry.speed_to_rpm(out.wheel_speed_m_s[i])
            self.bus.set_speed(i, -rpm if self.bus_p.invert[i] else rpm)
        if not allowed and self._enabled_motors and not any(abs(w) > 0 for w in out.wheel_speed_m_s):
            for i in range(2):
                self.bus.disable(i)
            self._enabled_motors = False

        target = out.steer_target_rad
        self.link.set_steer((round(target[0] * CDEG_PER_RAD), round(target[1] * CDEG_PER_RAD)))
        self.link.set_motion(self.agv_state, *out.body_cmd)

        dt = 0.0 if self._last_now is None else now_s - self._last_now
        self._last_now = now_s
        odom = self.odom.update(modules_from(steer, wheels), dt)
        return BaseSnapshot(now_s, out, odom, steer, wheels, faults, allowed, reason)

    def close(self) -> None:
        for i in range(2):
            try:
                self.bus.set_speed(i, 0.0)
                self.bus.disable(i)
            except (RuntimeError, ValueError, NotImplementedError):
                pass
        self.bus.close()
        self.link.request_enable(False)
