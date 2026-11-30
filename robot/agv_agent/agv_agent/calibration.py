"""Calibration wizards on the AGV (P3.6, docs/tuning.md). No ROS here.

A wizard runs inside manual control (the engineer's UI holds the control lock, safety rule 5), step by step:
`ready` (place the AGV, Next) -> `running` (the AGV samples and, for some procedures, moves slowly by itself) ->
`input` (enter a measurement, or accept the automatic one) -> `done` with a proposal of new parameter values.
The AGV never changes its own parameters: the PC saves the proposal as a new parameter version (with rollback).

Motion goes through the teleop path, so the manual speed limit, the 300 ms command timeout, the Mega's safety
chain and the detection rules all apply; on top, wizard motion is capped by CalibParams and stops when the UI's
status polls stop (keepalive), on any state change, E-stop or fault (the core then drops control).
"""

from __future__ import annotations

import json
import math
import statistics
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar

from fleet_api.params import CAMERAS, SPECS

from .robot import CameraReply, RobotView

Cmd = tuple[float, float, float]
STOP: Cmd = (0.0, 0.0, 0.0)
MAX_SERIES = 600  # points kept per plotted series
MAX_POINTS = 400  # scan points returned for the LiDAR plot


@dataclass(frozen=True)
class CalibParams:
    keepalive_timeout_s: float = 1.0  # wizard motion stops this long after the UI's last status poll
    max_speed_m_s: float = 0.2  # never above the manual limit (the core clamps again)
    max_yaw_rate_rad_s: float = 0.3
    accel_m_s2: float = 0.2
    yaw_accel_rad_s2: float = 0.3
    still_speed_m_s: float = 0.01  # "standing still" for sampling
    settle_s: float = 0.8  # wait after stopping before reading the end values
    imu_sample_s: float = 10.0
    lidar_sample_s: float = 2.0
    lidar_sector_rad: float = math.radians(25.0)  # wall points within this bearing of straight ahead
    wall_lane_m: float = 0.15  # odometry wizard: LiDAR wall reference within this lateral band
    steer_margin_deg: float = 5.0  # steering range = mechanical stops minus this margin
    creep_m: float = 0.05  # steering wizard: creep forward this far to point both wheels straight
    creep_speed_m_s: float = 0.05
    step_settle_s: float = 1.5  # motor step: record this long after the step ends
    timeout_s: float = 120.0  # a running phase longer than this fails

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if not (math.isfinite(value) and value > 0):
                raise ValueError(f"{name} must be > 0")


@dataclass(frozen=True)
class InputSpec:
    name: str
    label: str
    unit: str
    default: float | None  # None = required
    min: float
    max: float


class CalibrationError(ValueError):
    pass


CameraCall = Callable[[str, str], tuple[bool, str]]  # (camera, op: capture | solve | reset) -> (sent, message)


@dataclass
class Procedure:
    """Base class: phase handling, inputs, plotted series and the proposal."""

    current: dict[str, float]  # resolved parameter values in use
    p: CalibParams
    camera_call: CameraCall
    phase: str = "ready"
    message: str = ""
    inputs: dict[str, float] = field(default_factory=dict)
    series: dict[str, deque[tuple[float, float]]] = field(default_factory=dict)
    points: list[tuple[float, float]] = field(default_factory=list)
    line: list[tuple[float, float]] = field(default_factory=list)
    result: dict[str, float] = field(default_factory=dict)
    proposal: dict[str, float] = field(default_factory=dict)
    t0: float = 0.0
    phase_t: float = 0.0
    _cmd: Cmd = STOP

    NAME = ""
    TITLE = ""
    START_INPUTS: ClassVar[tuple[InputSpec, ...]] = ()
    END_INPUTS: ClassVar[tuple[InputSpec, ...]] = ()
    READY_PROMPT = ""
    END_PROMPT = ""
    MOVES = False

    # ---- lifecycle --------------------------------------------------------------------------------
    def begin(self, inputs: dict[str, float], now: float) -> None:
        self.inputs = self._take(self.START_INPUTS, inputs)
        self.t0 = self.phase_t = now
        self.message = self.READY_PROMPT

    def next(self, now: float) -> None:
        if self.phase != "ready":
            raise CalibrationError(f"next is not possible in phase {self.phase}")
        self._set_phase("running", now)
        self.on_run(now)

    def give(self, inputs: dict[str, float], now: float) -> None:
        if self.phase != "input":
            raise CalibrationError(f"no input expected in phase {self.phase}")
        self.inputs.update(self._take(self.END_INPUTS, inputs))
        if not self.finish(now):
            return  # still missing something: stays in input with a message
        self._set_phase("done", now)
        self.proposal = {k: self._clamp(k, v) for k, v in self.proposal.items()}

    def fail(self, why: str, now: float) -> None:
        self._set_phase("failed", now)
        self.message = why

    def update(self, view: RobotView, scan: list[tuple[float, float]], now: float) -> Cmd:
        if self.phase != "running":
            return STOP
        if now - self.phase_t > self.p.timeout_s:
            self.fail(f"{self.TITLE}: timed out", now)
            return STOP
        return self.on_update(view, scan, now)

    # ---- for subclasses -------------------------------------------------------------------------
    def on_run(self, now: float) -> None:
        return None

    def on_update(self, view: RobotView, scan: list[tuple[float, float]], now: float) -> Cmd:
        return STOP

    def finish(self, now: float) -> bool:
        """Compute the proposal from the end inputs; False = something is still missing (stay in input)."""
        return True

    def to_input(self, now: float, message: str) -> None:
        self._set_phase("input", now)
        self.message = message or self.END_PROMPT

    def done(self, now: float, message: str) -> None:
        self._set_phase("done", now)
        self.message = message
        self.proposal = {k: self._clamp(k, v) for k, v in self.proposal.items()}

    def record(self, name: str, t: float, v: float) -> None:
        self.series.setdefault(name, deque(maxlen=MAX_SERIES)).append((round(t - self.t0, 3), round(v, 5)))

    def ramp(self, target: Cmd, dt: float) -> Cmd:
        """Accelerate towards target at the wizard's limits."""
        dv, dw = self.p.accel_m_s2 * dt, self.p.yaw_accel_rad_s2 * dt
        vx = self._cmd[0] + max(-dv, min(dv, target[0] - self._cmd[0]))
        wz = self._cmd[2] + max(-dw, min(dw, target[2] - self._cmd[2]))
        self._cmd = (vx, 0.0, wz)
        return self._cmd

    # ---- helpers ----------------------------------------------------------------------------------
    def _set_phase(self, phase: str, now: float) -> None:
        self.phase, self.phase_t = phase, now
        if phase != "running":
            self._cmd = STOP

    @staticmethod
    def _take(specs: tuple[InputSpec, ...], given: dict[str, float]) -> dict[str, float]:
        out: dict[str, float] = {}
        for s in specs:
            v = given.get(s.name, s.default)
            if v is None:
                continue  # optional end inputs with no default (e.g. a tape measurement) may stay empty
            if not (isinstance(v, int | float) and math.isfinite(v) and s.min <= v <= s.max):
                raise CalibrationError(f"{s.label} must be {s.min:g}..{s.max:g} {s.unit}".rstrip())
            out[s.name] = float(v)
        unknown = set(given) - {s.name for s in specs}
        if unknown:
            raise CalibrationError(f"unknown inputs: {', '.join(sorted(unknown))}")
        return out

    @staticmethod
    def _clamp(name: str, v: float) -> float:
        s = SPECS[name]
        return round(max(s.min, min(s.max, v)), 6)

    def status(self) -> dict[str, Any]:
        expects = self.END_INPUTS if self.phase == "input" else self.START_INPUTS if self.phase == "ready" else ()
        return {
            "procedure": self.NAME, "title": self.TITLE, "phase": self.phase, "message": self.message,
            "moves": self.MOVES, "inputs": self.inputs,
            "expects": [vars(s) for s in expects],
            "series": {k: list(v) for k, v in self.series.items()},
            "points": self.points[:MAX_POINTS], "line": self.line, "result": self.result, "proposal": self.proposal,
        }


# ------------------------------------------------------------------ procedures


@dataclass
class ImuBias(Procedure):
    NAME = "imu_bias"
    TITLE = "IMU gyro bias"
    READY_PROMPT = "Park the AGV on level floor, nothing touching it. Next samples the gyro for 10 s."

    def on_run(self, now: float) -> None:
        self._samples: list[float] = []

    def on_update(self, view: RobotView, scan: list[tuple[float, float]], now: float) -> Cmd:
        if math.hypot(view.odom_velocity[0], view.odom_velocity[1]) > self.p.still_speed_m_s or \
                abs(view.odom_velocity[2]) > 0.02:
            self.fail("the AGV moved while sampling: start again", now)
            return STOP
        self._samples.append(view.gyro_z_rad_s)
        self.record("gyro_z_rad_s", now, view.gyro_z_rad_s)
        if now - self.phase_t >= self.p.imu_sample_s:
            residual = statistics.fmean(self._samples)
            spread = statistics.pstdev(self._samples)
            self.result = {"residual_rad_s": residual, "noise_rad_s": spread, "samples": len(self._samples)}
            cur = self.current["imu.gyro_bias_z_rad_s"]
            self.proposal = {"imu.gyro_bias_z_rad_s": cur + residual}
            self.done(now, f"gyro offset {residual:+.5f} rad/s on top of the current {cur:+.5f}")
        return STOP


def _wall_ahead(scan: list[tuple[float, float]], lane_m: float) -> float | None:
    """Distance to the nearest return straight ahead (median over a narrow band), in the base frame."""
    xs = sorted(x for x, y in scan if x > 0.2 and abs(y) <= lane_m)
    return statistics.median(xs[: max(1, len(xs) // 2)]) if xs else None


@dataclass
class OdometryLinear(Procedure):
    NAME = "odometry_linear"
    TITLE = "Odometry distance"
    MOVES = True
    START_INPUTS = (InputSpec("distance_m", "distance", "m", 2.0, 0.5, 5.0),)
    END_INPUTS = (InputSpec("measured_m", "measured distance", "m", None, 0.3, 6.0),)
    READY_PROMPT = ("Clear the path ahead (distance + 1 m), mark the floor at the AGV's front edge. A wall straight "
                    "ahead within 10 m gives an automatic LiDAR reference. Next drives forward slowly.")
    END_PROMPT = "Measure how far the AGV moved (tape, front edge), or leave it empty to use the LiDAR value."

    def on_run(self, now: float) -> None:
        self._start: tuple[float, float] | None = None
        self._wall0: float | None = None
        self._stopped_t: float | None = None
        self._last_t = now

    def _dist(self, view: RobotView) -> float:
        assert self._start is not None
        return math.hypot(view.odom_pose[0] - self._start[0], view.odom_pose[1] - self._start[1])

    def on_update(self, view: RobotView, scan: list[tuple[float, float]], now: float) -> Cmd:
        dt, self._last_t = max(0.0, now - self._last_t), now
        wall = _wall_ahead(scan, self.p.wall_lane_m)
        if self._start is None:
            self._start = (view.odom_pose[0], view.odom_pose[1])
            self._wall0 = wall
        d = self._dist(view)
        self.record("odometry_m", now, d)
        if self._wall0 is not None and wall is not None:
            self.record("lidar_m", now, self._wall0 - wall)
        target = self.inputs["distance_m"]
        if self._stopped_t is None:
            remaining = target - d
            v = min(self.p.max_speed_m_s, math.sqrt(max(0.0, 2.0 * self.p.accel_m_s2 * remaining)))
            if remaining <= 0.005:
                self._stopped_t = now
                self._cmd = STOP
                return STOP
            return self.ramp((max(v, 0.02), 0.0, 0.0), dt)
        if now - self._stopped_t < self.p.settle_s:
            return STOP
        lidar = (self._wall0 - wall) if self._wall0 is not None and wall is not None else None
        self.result = {"odometry_m": d, **({"lidar_m": lidar} if lidar is not None else {})}
        self.to_input(now, self.END_PROMPT + (f" LiDAR: {lidar:.3f} m." if lidar is not None else
                                              " No LiDAR reference (no wall ahead): measure with a tape."))
        return STOP

    def finish(self, now: float) -> bool:
        odo = self.result["odometry_m"]
        truth = self.inputs.get("measured_m", self.result.get("lidar_m"))
        if truth is None:
            self.message = "enter the measured distance (no LiDAR reference)"
            return False
        ratio = truth / odo
        self.result.update({"reference_m": truth, "ratio": ratio})
        self.proposal = {"odometry.linear_scale": self.current["odometry.linear_scale"] * ratio}
        self.message = f"odometry {odo:.3f} m, reference {truth:.3f} m: scale x{ratio:.4f}"
        return True


def _unwrap(prev: float, new: float) -> float:
    return prev + math.remainder(new - prev, 2.0 * math.pi)


@dataclass
class OdometryAngular(Procedure):
    NAME = "odometry_angular"
    TITLE = "Odometry rotation"
    MOVES = True
    START_INPUTS = (InputSpec("turns", "turns", "", 1.0, 0.5, 3.0),)
    READY_PROMPT = ("Needs 1 m of free space around the AGV. Calibrate the IMU bias first: the gyro is the "
                    "reference. Next spins the AGV on the spot.")

    def on_run(self, now: float) -> None:
        self._odo = self._gyro = 0.0
        self._prev_yaw: float | None = None
        self._last_t = now
        self._stopped_t: float | None = None

    def on_update(self, view: RobotView, scan: list[tuple[float, float]], now: float) -> Cmd:
        dt, self._last_t = max(0.0, now - self._last_t), now
        if self._prev_yaw is not None:
            self._odo += math.remainder(view.odom_pose[2] - self._prev_yaw, 2.0 * math.pi)
        self._prev_yaw = view.odom_pose[2]
        self._gyro += view.gyro_z_rad_s * dt
        self.record("odometry_deg", now, math.degrees(self._odo))
        self.record("gyro_deg", now, math.degrees(self._gyro))
        target = 2.0 * math.pi * self.inputs["turns"]
        if self._stopped_t is None:
            remaining = target - self._gyro
            if remaining <= math.radians(0.5):
                self._stopped_t = now
                self._cmd = STOP
                return STOP
            w = min(self.p.max_yaw_rate_rad_s, math.sqrt(max(0.0, 2.0 * self.p.yaw_accel_rad_s2 * remaining)))
            return self.ramp((0.0, 0.0, max(w, 0.03)), dt)
        if now - self._stopped_t < self.p.settle_s:
            return STOP
        if abs(self._odo) < 0.5:
            self.fail("odometry saw almost no rotation", now)
            return STOP
        ratio = self._gyro / self._odo
        self.result = {"odometry_deg": math.degrees(self._odo), "gyro_deg": math.degrees(self._gyro), "ratio": ratio}
        self.proposal = {"odometry.angular_scale": self.current["odometry.angular_scale"] * ratio}
        self.done(now, f"odometry {math.degrees(self._odo):.1f} deg, gyro {math.degrees(self._gyro):.1f} deg: "
                       f"scale x{ratio:.4f}")
        return STOP


def fit_line(points: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Total least squares line: (normal angle, distance from the origin along the normal, RMS residual)."""
    n = len(points)
    if n < 10:
        raise CalibrationError("too few wall points")
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    sxx = sum((x - mx) ** 2 for x, _ in points)
    syy = sum((y - my) ** 2 for _, y in points)
    sxy = sum((x - mx) * (y - my) for x, y in points)
    direction = 0.5 * math.atan2(2.0 * sxy, sxx - syy)  # principal axis
    normal = direction + math.pi / 2.0
    nx, ny = math.cos(normal), math.sin(normal)
    dist = mx * nx + my * ny
    if dist < 0:
        normal, dist, nx, ny = normal + math.pi, -dist, -nx, -ny
    rms = math.sqrt(sum((x * nx + y * ny - dist) ** 2 for x, y in points) / n)
    return math.remainder(normal, 2.0 * math.pi), dist, rms


@dataclass
class LidarOffset(Procedure):
    NAME = "lidar_offset"
    TITLE = "LiDAR mounting"
    START_INPUTS = (InputSpec("wall_distance_m", "wall distance from the AGV centre", "m", None, 0.5, 8.0),)
    READY_PROMPT = ("Square the AGV to a flat wall straight ahead (use a square on the chassis). Measure the "
                    "distance from the AGV centre to the wall and enter it. Next reads the LiDAR for 2 s.")

    def on_run(self, now: float) -> None:
        if "wall_distance_m" not in self.inputs:
            self.fail("enter the measured wall distance first", now)
        self._pts: list[tuple[float, float]] = []

    def on_update(self, view: RobotView, scan: list[tuple[float, float]], now: float) -> Cmd:
        expect = self.inputs["wall_distance_m"]
        for x, y in scan:
            if x > 0.2 and abs(math.atan2(y, x)) <= self.p.lidar_sector_rad and abs(x - expect) < 0.5 + 0.2 * expect:
                self._pts.append((x, y))
        if now - self.phase_t < self.p.lidar_sample_s:
            return STOP
        try:
            angle, dist, rms = fit_line(self._pts)
        except CalibrationError as exc:
            self.fail(f"{exc}: is the wall within the expected distance?", now)
            return STOP
        if rms > 0.03 or abs(angle) > math.radians(20):
            self.fail(f"wall fit too poor (rms {rms * 100:.1f} cm, angle {math.degrees(angle):.1f} deg)", now)
            return STOP
        step = max(1, len(self._pts) // MAX_POINTS)
        self.points = [(round(x, 3), round(y, 3)) for x, y in self._pts[::step]]
        half = math.tan(self.p.lidar_sector_rad) * dist
        nx, ny = math.cos(angle), math.sin(angle)
        self.line = [(round(dist * nx - t * ny, 3), round(dist * ny + t * nx, 3)) for t in (-half, half)]
        self.result = {"wall_angle_deg": math.degrees(angle), "fitted_m": dist, "measured_m": expect,
                       "rms_m": rms, "points": len(self._pts)}
        self.proposal = {"lidar.yaw_rad": math.remainder(self.current["lidar.yaw_rad"] - angle, 2.0 * math.pi),
                         "lidar.x_m": self.current["lidar.x_m"] + (expect - dist)}
        self.done(now, f"wall seen at {math.degrees(angle):+.2f} deg and {dist:.3f} m (measured {expect:.3f} m). "
                       "Applies after the AGV restarts.")
        return STOP


@dataclass
class SteeringZero(Procedure):
    NAME = "steering_zero"
    TITLE = "Steering zero and range"
    MOVES = True
    END_INPUTS = (
        InputSpec("left_deg", "left wheel angle from straight (+ = left)", "deg", None, -30.0, 30.0),
        InputSpec("right_deg", "right wheel angle from straight (+ = left)", "deg", None, -30.0, 30.0),
        InputSpec("stop_min_deg", "mechanical stop, right turn end", "deg", None, -180.0, 0.0),
        InputSpec("stop_max_deg", "mechanical stop, left turn end", "deg", None, 0.0, 180.0),
    )
    READY_PROMPT = "Clear 10 cm ahead. Next creeps the AGV forward 5 cm so both wheels point straight (0 deg)."
    END_PROMPT = ("Both wheels are commanded straight. Measure each wheel's angle against the chassis (straight "
                  "edge). Optionally enter the mechanical steering stops to set the range (minus a 5 deg margin).")

    def on_run(self, now: float) -> None:
        self._start: tuple[float, float] | None = None
        self._last_t = now
        self._stopped_t: float | None = None

    def on_update(self, view: RobotView, scan: list[tuple[float, float]], now: float) -> Cmd:
        dt, self._last_t = max(0.0, now - self._last_t), now
        if self._start is None:
            self._start = (view.odom_pose[0], view.odom_pose[1])
        moved = math.hypot(view.odom_pose[0] - self._start[0], view.odom_pose[1] - self._start[1])
        self.record("left_deg", now, math.degrees(view.steering_rad[0]))
        self.record("right_deg", now, math.degrees(view.steering_rad[1]))
        if self._stopped_t is None:
            if moved >= self.p.creep_m:
                self._stopped_t = now
                self._cmd = STOP
                return STOP
            return self.ramp((self.p.creep_speed_m_s, 0.0, 0.0), dt)
        if now - self._stopped_t < self.p.settle_s:
            return STOP
        self.result = {"left_readback_deg": math.degrees(view.steering_rad[0]),
                       "right_readback_deg": math.degrees(view.steering_rad[1])}
        self.to_input(now, self.END_PROMPT)
        return STOP

    def finish(self, now: float) -> bool:
        missing = [n for n in ("left_deg", "right_deg") if n not in self.inputs]
        if missing:
            self.message = "enter both wheel angles"
            return False
        # TODO(hardware): confirm the sign of the Mega home offset against a measured wheel on the AGV.
        self.proposal = {
            "steering.home_offset_left_deg": self.current["steering.home_offset_left_deg"] - self.inputs["left_deg"],
            "steering.home_offset_right_deg": self.current["steering.home_offset_right_deg"] - self.inputs["right_deg"],
        }
        if "stop_min_deg" in self.inputs and "stop_max_deg" in self.inputs:
            lo = self.inputs["stop_min_deg"] + self.p.steer_margin_deg
            hi = self.inputs["stop_max_deg"] - self.p.steer_margin_deg
            if lo >= 0 or hi <= 0:
                raise CalibrationError("the steering stops leave no range around straight ahead")
            self.proposal.update({"steering.min_deg": lo, "steering.max_deg": hi})
        self.message = "new home offsets (and range) apply after the AGV restarts and homes"
        return True


def step_metrics(series: list[tuple[float, float]], step_v: float, t_on: float, t_off: float) -> dict[str, float]:
    """Rise time 10-90 %, overshoot and steady-state error of a velocity step response."""
    on = [(t, v) for t, v in series if t_on <= t <= t_off]
    if len(on) < 5:
        raise CalibrationError("too few samples")
    t10 = next((t for t, v in on if v >= 0.1 * step_v), None)
    t90 = next((t for t, v in on if v >= 0.9 * step_v), None)
    peak = max(v for _, v in on)
    tail = [v for t, v in on if t >= t_off - 0.5]
    steady = statistics.fmean(tail) if tail else on[-1][1]
    return {
        "rise_time_s": (t90 - t10) if t10 is not None and t90 is not None else math.inf,
        "overshoot_pct": max(0.0, (peak - step_v) / step_v * 100.0),
        "steady_error_pct": (step_v - steady) / step_v * 100.0,
    }


@dataclass
class MotorStep(Procedure):
    NAME = "motor_step"
    TITLE = "Hub motor step response"
    MOVES = True
    START_INPUTS = (InputSpec("step_m_s", "step speed", "m/s", 0.2, 0.05, 0.3),
                    InputSpec("duration_s", "step length", "s", 2.0, 1.0, 4.0))
    READY_PROMPT = ("Clear 1.5 m ahead. Next steps the speed command and records the measured speed. Change "
                    "drive.speed_kp / speed_ki in the parameter table and run it again to compare.")

    def on_run(self, now: float) -> None:
        self._on_t = now

    def on_update(self, view: RobotView, scan: list[tuple[float, float]], now: float) -> Cmd:
        t = now - self._on_t
        v, dur = self.inputs["step_m_s"], self.inputs["duration_s"]
        cmd = (v, 0.0, 0.0) if t < dur else STOP
        self.record("command_m_s", now, cmd[0])
        self.record("measured_m_s", now, view.odom_velocity[0])
        if t < dur + self.p.step_settle_s:
            return cmd
        on = self._on_t - self.t0
        self.result = step_metrics(list(self.series["measured_m_s"]), v, on, on + dur)
        self.result["kp"], self.result["ki"] = self.current["drive.speed_kp"], self.current["drive.speed_ki"]
        r = self.result
        self.done(now, f"rise {r['rise_time_s']:.2f} s, overshoot {r['overshoot_pct']:.0f} %, steady error "
                       f"{r['steady_error_pct']:.1f} % (base acceleration limit applies)")
        return STOP


@dataclass
class CameraIntrinsics(Procedure):
    NAME = "camera_intrinsics"
    TITLE = "Camera intrinsics"
    START_INPUTS = (InputSpec("camera", f"camera (0 = {CAMERAS[0]}, 1 = {CAMERAS[1]})", "", 0, 0, len(CAMERAS) - 1),)
    END_INPUTS = (InputSpec("solve", "solve now (1)", "", 1, 1, 1),)
    READY_PROMPT = ("Hold the 9x6 checkerboard (25 mm squares) in front of the camera. Next captures a view; "
                    "capture at least 8 views with the board tilted and in different parts of the image.")

    @property
    def cam(self) -> str:
        return CAMERAS[int(self.inputs["camera"])]

    def begin(self, inputs: dict[str, float], now: float) -> None:
        super().begin(inputs, now)
        self._seq_seen = -1
        self._pending = ""
        self.camera_call(self.cam, "reset")

    def next(self, now: float) -> None:
        if self.phase not in ("ready", "input"):
            raise CalibrationError(f"next is not possible in phase {self.phase}")
        if self._pending:
            raise CalibrationError(f"waiting for the camera ({self._pending})")
        ok, msg = self.camera_call(self.cam, "capture")
        if not ok:
            raise CalibrationError(msg)
        self._pending = "capture"
        self._set_phase("running", now)

    def give(self, inputs: dict[str, float], now: float) -> None:
        if self.phase != "input":
            raise CalibrationError(f"capture {self.result.get('needed', 8):.0f} views first")
        self._take(self.END_INPUTS, inputs)
        ok, msg = self.camera_call(self.cam, "solve")
        if not ok:
            raise CalibrationError(msg)
        self._pending = "solve"
        self._set_phase("running", now)

    def on_update(self, view: RobotView, scan: list[tuple[float, float]], now: float) -> Cmd:
        reply = view.camera_calib.get(self.cam)
        if reply is None or reply.seq == self._seq_seen or reply.op != self._pending:
            return STOP
        self._seq_seen = reply.seq
        self._pending = ""
        d = reply.data
        if reply.op == "capture":
            views, needed = int(d.get("views", 0)), int(d.get("needed", 8))
            self.result.update({"views": views, "needed": needed})
            self.record("views", now, views)
            msg = str(d.get("message", ""))
            if views >= needed:
                self.to_input(now, f"{msg}. {views} views: capture more (Next) or solve.")
            else:
                self._set_phase("ready", now)
                self.message = f"{msg}. {views}/{needed} views."
            return STOP
        if not reply.ok:
            self._set_phase("input", now)
            self.message = f"solve failed: {d.get('message', '')}"
            return STOP
        self.result.update({k: float(d[k]) for k in ("fx", "fy", "cx", "cy", "k1", "k2", "rms_px") if k in d})
        self.proposal = {f"camera.{self.cam}.{k}": float(d[k]) for k in ("fx", "fy", "cx", "cy", "k1", "k2")}
        self.done(now, f"{self.cam}: fx {d['fx']:.1f} px, fy {d['fy']:.1f} px, reprojection {d['rms_px']:.2f} px")
        return STOP


PROCEDURES: dict[str, type[Procedure]] = {
    c.NAME: c for c in (ImuBias, OdometryLinear, OdometryAngular, LidarOffset, SteeringZero, MotorStep,
                        CameraIntrinsics)
}


def parse_reply(seq: int, op: str, ok: bool, message: str) -> CameraReply:
    try:
        data = json.loads(message) if message else {}
    except json.JSONDecodeError:
        data = {"message": message}
    return CameraReply(seq, op, ok, data if isinstance(data, dict) else {"message": message})


@dataclass
class Session:
    """One running wizard, bound to the control lock's session id."""

    session_id: str
    proc: Procedure
    last_seen: float

    @classmethod
    def start(cls, session_id: str, procedure: str, inputs: dict[str, float], current: dict[str, float],
              params: CalibParams, camera_call: CameraCall, now: float) -> Session:
        kind = PROCEDURES.get(procedure)
        if kind is None:
            raise CalibrationError(f"unknown procedure {procedure!r}; one of {', '.join(PROCEDURES)}")
        proc = kind(current=current, p=params, camera_call=camera_call)
        proc.begin(inputs, now)
        return cls(session_id, proc, now)

    @property
    def finished(self) -> bool:
        return self.proc.phase in ("done", "failed", "cancelled")

    def status(self) -> dict[str, Any]:
        return {"session_id": self.session_id, **self.proc.status()}
