"""Velocity command -> steering targets and wheel speeds, with every limit applied (CLAUDE.md safety rules 3, 6).

Pure Python, no ROS. Order of operations each cycle:
1. pick the command source: manual (teleop) if fresh, else autonomous (Nav2) if fresh, else zero;
   "fresh" = newer than 300 ms (manual) / 500 ms (autonomous). A stale command means zero wheel speed now.
2. clamp to the mode's speed limit and the yaw-rate limit, then scale down so no wheel exceeds the speed limit;
3. ramp toward the target with the acceleration limits (0.44 m/s^2, yaw acceleration);
4. inverse kinematics against the held/measured steering angles;
5. scale both wheels by how well the modules are aligned with their targets (no driving sideways while turning).
Losing permission to move (contactor open, link down, motor fault) zeroes the output and resets the ramp.

drive_type "skid" (test bot, docs/testbot.md): the two "modules" are the left and right wheel sides with fixed
steering at 0; sideways speed is dropped and step 4/5 become v_side = vx - wz * y_side.
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass, field

from fleet_api.limits import SafetyLimits, clamp_velocity

from .swerve import IkResult, ModuleState, SwerveGeometry, alignment_scale, inverse

DEFAULT_MAX_YAW_ACCEL_RAD_S2 = 1.5
DRIVE_TYPES = ("swerve", "skid")
MAX_DT_S = 0.1  # a longer loop gap is treated as this (keeps the ramp bounded after a stall)


class Source(enum.Enum):
    NONE = "none"
    MANUAL = "manual"
    AUTO = "auto"


@dataclass(frozen=True)
class CoreParams:
    limits: SafetyLimits = field(default_factory=SafetyLimits)
    geometry: SwerveGeometry = field(default_factory=SwerveGeometry)
    max_yaw_accel_rad_s2: float = DEFAULT_MAX_YAW_ACCEL_RAD_S2
    drive_type: str = "swerve"  # swerve (AGV) | skid (test bot: fixed wheels, no sideways motion)

    def __post_init__(self) -> None:
        if self.drive_type not in DRIVE_TYPES:
            raise ValueError(f"drive_type must be one of {DRIVE_TYPES}")
        if not (math.isfinite(self.max_yaw_accel_rad_s2) and self.max_yaw_accel_rad_s2 > 0):
            raise ValueError("max_yaw_accel_rad_s2 must be positive")


@dataclass(frozen=True)
class CoreOutput:
    steer_target_rad: tuple[float, float]
    wheel_speed_m_s: tuple[float, float]  # signed, module frame, after alignment scaling
    body_cmd: tuple[float, float, float]  # what is actually commanded (vx, vy, wz)
    source: Source
    timed_out: bool  # a command source went stale this cycle
    reachable: bool
    alignment: float


@dataclass
class _Cmd:
    vx: float
    vy: float
    wz: float
    stamp_s: float


class DriverCore:
    def __init__(self, params: CoreParams | None = None) -> None:
        self.p = params or CoreParams()
        self._manual: _Cmd | None = None
        self._auto: _Cmd | None = None
        self._body = (0.0, 0.0, 0.0)
        self._steer: tuple[float, float] | None = None
        self._last_now: float | None = None
        self._was_active = False

    def command(self, vx: float, vy: float, wz: float, source: Source, now_s: float) -> None:
        if not (math.isfinite(vx) and math.isfinite(vy) and math.isfinite(wz)):
            vx = vy = wz = 0.0  # garbage in -> stop, but still counts as a live command
        cmd = _Cmd(vx, vy, wz, now_s)
        if source is Source.MANUAL:
            self._manual = cmd
        elif source is Source.AUTO:
            self._auto = cmd

    def stop(self) -> None:
        """Drop all commands (e.g. soft E-stop from the agent). Output is zero until a new command arrives."""
        self._manual = self._auto = None
        self._body = (0.0, 0.0, 0.0)

    def _select(self, now: float) -> tuple[_Cmd | None, Source, bool]:
        lim = self.p.limits
        manual_ok = self._manual is not None and now - self._manual.stamp_s <= lim.cmd_timeout_manual_s
        auto_ok = self._auto is not None and now - self._auto.stamp_s <= lim.cmd_timeout_auto_s
        timed_out = False
        if self._manual is not None and not manual_ok:
            self._manual, timed_out = None, True
        if self._auto is not None and not auto_ok:
            self._auto, timed_out = None, True
        if manual_ok:
            return self._manual, Source.MANUAL, timed_out
        if auto_ok:
            return self._auto, Source.AUTO, timed_out
        return None, Source.NONE, timed_out

    def _wheel_cap(self, vx: float, vy: float, wz: float, vmax: float) -> tuple[float, float, float]:
        worst = max(math.hypot(vx - wz * y, vy) for y in self.p.geometry.module_y)
        if worst > vmax > 0:
            s = vmax / worst
            return vx * s, vy * s, wz * s
        return vx, vy, wz

    def update(self, now_s: float, measured_steer_rad: tuple[float, float], motion_allowed: bool) -> CoreOutput:
        lim = self.p.limits
        dt = 0.0 if self._last_now is None else min(MAX_DT_S, max(0.0, now_s - self._last_now))
        self._last_now = now_s
        if self._steer is None:
            self._steer = measured_steer_rad
        cmd, source, timed_out = self._select(now_s)

        if cmd is None or not motion_allowed:
            # Rule 3: zero wheel speed immediately; hold the steering where it is.
            self._body = (0.0, 0.0, 0.0)
            return CoreOutput(self._steer, (0.0, 0.0), self._body, source, timed_out, True, 0.0)

        vmax = lim.manual_max_speed_m_s if source is Source.MANUAL else lim.max_speed_m_s
        skid = self.p.drive_type == "skid"
        vy_cmd = 0.0 if skid else cmd.vy  # a skid-steer base cannot move sideways
        tx, ty, tw = clamp_velocity(cmd.vx, vy_cmd, cmd.wz, vmax, lim.max_yaw_rate_rad_s)
        tx, ty, tw = self._wheel_cap(tx, ty, tw, vmax)

        bx, by, bw = self._body
        dvx, dvy = tx - bx, ty - by
        dv = math.hypot(dvx, dvy)
        step = lim.max_accel_m_s2 * dt
        if dv > step:
            dvx, dvy = dvx * step / dv, dvy * step / dv
        wstep = self.p.max_yaw_accel_rad_s2 * dt
        dw = max(-wstep, min(wstep, tw - bw))
        self._body = (bx + dvx, by + dvy, bw + dw)

        if skid:
            bx, _, bw = self._body
            self._steer = (0.0, 0.0)
            speeds = tuple(bx - bw * y for y in self.p.geometry.module_y)
            return CoreOutput(self._steer, (speeds[0], speeds[1]), self._body, source, timed_out, True, 1.0)

        ik: IkResult = inverse(*self._body, current=self._steer, g=self.p.geometry)
        self._steer = (ik.modules[0].angle_rad, ik.modules[1].angle_rad)
        scale = alignment_scale(measured_steer_rad, ik.modules) if ik.reachable else 0.0
        speeds = (ik.modules[0].speed_m_s * scale, ik.modules[1].speed_m_s * scale)
        # Continue the ramp from what was really commanded, so alignment never causes a speed jump later.
        self._body = (self._body[0] * scale, self._body[1] * scale, self._body[2] * scale)
        return CoreOutput(self._steer, speeds, self._body, source, timed_out, ik.reachable, scale)


def modules_from(steer_rad: tuple[float, float], speed_m_s: tuple[float, float]) -> tuple[ModuleState, ModuleState]:
    return ModuleState(steer_rad[0], speed_m_s[0]), ModuleState(steer_rad[1], speed_m_s[1])
