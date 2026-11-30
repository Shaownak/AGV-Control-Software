"""Tunable AGV parameters (calibration and tuning, P3.6): the catalog and the versioned parameter set.

Every tunable parameter has a default, a unit, a range and a target saying where it lands on the AGV:

- `base`: a ROS parameter of the base driver (`ros_name`). Live ones are set on the running node.
- `mega`: a Mega configuration key the base driver sends at link start (`mega.<ros_name>`, integer after
  `ros_scale`). Applies when the AGV stack restarts.
- `urdf`: a launch / robot description argument (LiDAR mounting, track). Applies when the AGV stack restarts.
- `camera`: camera intrinsics. The agent uses them at once (detection bearings); kept for the vision node.

The PC keeps every version per AGV (rollback = publishing an older version's values as a new version). The AGV
stores the active set (config kind `params`, doc id `tuning`); the launch file reads it at start. Speed and
acceleration limits are not tunable here (safety rule 6: they come from the site configuration).
Spec: docs/tuning.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from pydantic import Field, field_validator, model_validator

from .models import FleetModel

PARAMS_FORMAT: Literal["fcs.params"] = "fcs.params"
TUNING_DOC_ID = "tuning"
CAMERAS = ("front", "rear")
CAMERA_WIDTH_PX = 1280  # must match agv_vision / the agent's camera_width
CAMERA_HEIGHT_PX = 720
DEFAULT_CAMERA_HFOV_RAD = math.radians(60.0)  # TODO(hardware): C260 field of view (until calibrated)
DEFAULT_FX_PX = round((CAMERA_WIDTH_PX / 2) / math.tan(DEFAULT_CAMERA_HFOV_RAD / 2), 1)


class ParamTarget(StrEnum):
    BASE = "base"
    MEGA = "mega"
    URDF = "urdf"
    CAMERA = "camera"


@dataclass(frozen=True)
class ParamSpec:
    name: str
    group: str
    unit: str
    default: float
    min: float
    max: float
    target: ParamTarget
    ros_name: str
    live: bool
    description: str
    ros_scale: float = 1.0  # value on the AGV = value * ros_scale (rounded for mega keys)
    hardware_todo: bool = False  # the real hardware path does not use it yet (TODO(hardware))


def _camera_specs(cam: str) -> tuple[ParamSpec, ...]:
    g = f"camera_{cam}"
    t = ParamTarget.CAMERA
    return (
        ParamSpec(
            f"camera.{cam}.fx",
            g,
            "px",
            DEFAULT_FX_PX,
            100.0,
            5000.0,
            t,
            "fx",
            True,
            f"{cam} camera focal length x (sets the horizontal field of view for detection bearings)",
        ),
        ParamSpec(
            f"camera.{cam}.fy",
            g,
            "px",
            DEFAULT_FX_PX,
            100.0,
            5000.0,
            t,
            "fy",
            True,
            f"{cam} camera focal length y",
        ),
        ParamSpec(
            f"camera.{cam}.cx",
            g,
            "px",
            CAMERA_WIDTH_PX / 2,
            0.0,
            CAMERA_WIDTH_PX,
            t,
            "cx",
            True,
            f"{cam} camera principal point x",
        ),
        ParamSpec(
            f"camera.{cam}.cy",
            g,
            "px",
            CAMERA_HEIGHT_PX / 2,
            0.0,
            CAMERA_HEIGHT_PX,
            t,
            "cy",
            True,
            f"{cam} camera principal point y",
        ),
        ParamSpec(f"camera.{cam}.k1", g, "", 0.0, -2.0, 2.0, t, "k1", True, f"{cam} radial distortion k1"),
        ParamSpec(f"camera.{cam}.k2", g, "", 0.0, -2.0, 2.0, t, "k2", True, f"{cam} radial distortion k2"),
    )


_B, _M, _U = ParamTarget.BASE, ParamTarget.MEGA, ParamTarget.URDF

PARAM_SPECS: tuple[ParamSpec, ...] = (
    ParamSpec(
        "steering.home_offset_left_deg",
        "steering",
        "deg",
        0.0,
        -180.0,
        180.0,
        _M,
        "home_offset_cdeg_0",
        False,
        "left module: home switch to straight ahead",
        100.0,
    ),
    ParamSpec(
        "steering.home_offset_right_deg",
        "steering",
        "deg",
        0.0,
        -180.0,
        180.0,
        _M,
        "home_offset_cdeg_1",
        False,
        "right module: home switch to straight ahead",
        100.0,
    ),
    ParamSpec(
        "steering.min_deg",
        "steering",
        "deg",
        -90.0,
        -180.0,
        0.0,
        _M,
        "steer_min_cdeg",
        False,
        "steering range, lower end (keep a margin to the mechanical stop)",
        100.0,
    ),
    ParamSpec(
        "steering.max_deg",
        "steering",
        "deg",
        90.0,
        0.0,
        180.0,
        _M,
        "steer_max_cdeg",
        False,
        "steering range, upper end (keep a margin to the mechanical stop)",
        100.0,
    ),
    ParamSpec(
        "drive.wheel_diameter_m",
        "drive",
        "m",
        0.102,
        0.05,
        0.3,
        _B,
        "wheel_diameter_m",
        False,
        "hub motor wheel diameter",
    ),
    ParamSpec(
        "drive.track_m",
        "drive",
        "m",
        0.40,
        0.2,
        1.0,
        _U,
        "track_m",
        False,
        "distance between the two steering axes",
    ),
    ParamSpec(
        "drive.speed_kp",
        "drive",
        "",
        1.0,
        0.0,
        10.0,
        _B,
        "motor_speed_kp",
        True,
        "hub motor speed loop proportional gain",
        hardware_todo=True,
    ),
    ParamSpec(
        "drive.speed_ki",
        "drive",
        "1/s",
        0.0,
        0.0,
        50.0,
        _B,
        "motor_speed_ki",
        True,
        "hub motor speed loop integral gain",
        hardware_todo=True,
    ),
    ParamSpec(
        "odometry.linear_scale",
        "odometry",
        "",
        1.0,
        0.8,
        1.2,
        _B,
        "odom_linear_scale",
        True,
        "wheel odometry distance correction (true / measured)",
    ),
    ParamSpec(
        "odometry.angular_scale",
        "odometry",
        "",
        1.0,
        0.8,
        1.2,
        _B,
        "odom_angular_scale",
        True,
        "wheel odometry rotation correction (true / measured)",
    ),
    ParamSpec(
        "imu.gyro_bias_z_rad_s",
        "imu",
        "rad/s",
        0.0,
        -0.1,
        0.1,
        _B,
        "gyro_bias_z_rad_s",
        True,
        "gyro z offset, subtracted from the yaw rate",
    ),
    ParamSpec(
        "lidar.x_m",
        "lidar",
        "m",
        0.0,
        -1.0,
        1.0,
        _U,
        "lidar_x_m",
        False,
        "LiDAR position ahead of the base centre",
    ),
    ParamSpec(
        "lidar.y_m",
        "lidar",
        "m",
        0.0,
        -1.0,
        1.0,
        _U,
        "lidar_y_m",
        False,
        "LiDAR position left of the base centre",
    ),
    ParamSpec(
        "lidar.yaw_rad",
        "lidar",
        "rad",
        math.pi,
        -math.pi,
        math.pi,
        _U,
        "lidar_yaw_rad",
        False,
        "LiDAR mounting yaw (RPLIDAR cable to the front = pi)",
    ),
    *(s for cam in CAMERAS for s in _camera_specs(cam)),
)

SPECS: dict[str, ParamSpec] = {s.name: s for s in PARAM_SPECS}


def defaults() -> dict[str, float]:
    return {s.name: s.default for s in PARAM_SPECS}


def check_values(values: dict[str, float]) -> list[str]:
    """Problems with a (partial) value map: unknown names, non-finite values, ranges, cross rules."""
    errors: list[str] = []
    for name, v in values.items():
        spec = SPECS.get(name)
        if spec is None:
            errors.append(f"unknown parameter {name}")
        elif not isinstance(v, int | float) or isinstance(v, bool) or not math.isfinite(v):
            errors.append(f"{name} must be a finite number")
        elif not spec.min <= v <= spec.max:
            errors.append(f"{name}={v:g} outside [{spec.min:g}, {spec.max:g}] {spec.unit}".rstrip())
    if not errors:
        full = {**defaults(), **values}
        if full["steering.min_deg"] >= full["steering.max_deg"]:
            errors.append("steering.min_deg must be below steering.max_deg")
    return errors


class ParamSet(FleetModel):
    """One version of an AGV's tunable parameters. `values` holds only parameters that differ from the catalog
    defaults or were set explicitly; missing ones use the default."""

    format: Literal["fcs.params"] = PARAMS_FORMAT
    params_version: int = Field(ge=1)
    values: dict[str, float] = Field(default_factory=dict)
    note: str = Field(default="", max_length=200)
    based_on: int = Field(default=0, ge=0)  # rollback: the version whose values were restored

    @field_validator("values")
    @classmethod
    def _known(cls, v: dict[str, float]) -> dict[str, float]:
        errors = check_values(v)
        if errors:
            raise ValueError("; ".join(errors))
        return dict(sorted(v.items()))

    @model_validator(mode="after")
    def _rollback(self) -> ParamSet:
        if self.based_on >= self.params_version:
            raise ValueError("based_on must name an earlier version")
        return self

    def resolved(self) -> dict[str, float]:
        return {**defaults(), **self.values}

    def to_doc(self) -> dict[str, object]:
        return self.model_dump(mode="json")


def ros_overrides(values: dict[str, float], target: ParamTarget) -> dict[str, float | int]:
    """AGV-side names and values for one target (defaults filled in); mega keys are integers."""
    full = {**defaults(), **values}
    out: dict[str, float | int] = {}
    for s in PARAM_SPECS:
        if s.target is not target:
            continue
        v = full[s.name] * s.ros_scale
        out[s.ros_name] = round(v) if target is ParamTarget.MEGA else float(v)
    return out


def camera_intrinsics(values: dict[str, float], camera: str) -> dict[str, float]:
    full = {**defaults(), **values}
    return {k: full[f"camera.{camera}.{k}"] for k in ("fx", "fy", "cx", "cy", "k1", "k2")}


def hfov_rad(fx_px: float, width_px: float = CAMERA_WIDTH_PX) -> float:
    """Horizontal field of view of a pinhole camera."""
    return 2.0 * math.atan((width_px / 2.0) / fx_px)


def changed(old: dict[str, float], new: dict[str, float], rel_tol: float = 1e-9) -> list[str]:
    """Names whose resolved value differs between two value maps."""
    a, b = {**defaults(), **old}, {**defaults(), **new}
    return [n for n in SPECS if not math.isclose(a[n], b[n], rel_tol=rel_tol, abs_tol=1e-12)]
