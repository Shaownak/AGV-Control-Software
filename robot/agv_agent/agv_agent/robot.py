"""The agent's view of the robot (inputs) and the actions it can take on it (outputs).

`node.py` fills `RobotView` from ROS topics every cycle and implements `RobotPort` with ROS services, actions
and publishers. Tests use `FakeRobot`. Keeping this boundary small is what lets the agent core run without ROS.
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass, field
from typing import Any, Protocol

from fleet_api.maps import MapDoc, encode_gray_png

from .frontier import ExploreParams, Frontier

HOMED = 2
HOMING_FAILED = 3


@dataclass
class CameraReply:
    """Latest answer of a vision calibration service (camera intrinsics wizard), filled in by the ROS node."""

    seq: int
    op: str
    ok: bool
    data: dict[str, Any]


class NavResult(enum.Enum):
    NONE = "none"  # no goal sent yet
    ACTIVE = "active"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class RobotView:
    """Snapshot of the robot, refreshed by the ROS node every cycle. Ages are seconds since the last message
    (math.inf = never received)."""

    # base driver (agv_interfaces/BaseStatus)
    base_age_s: float = math.inf
    base_link_ready: bool = False
    base_link_fault: str = ""
    contactor_closed: bool = False
    fault_bits: int = 0
    estop_inputs: int = 0
    homing_state: tuple[int, int] = (0, 0)
    motor_faults: tuple[int, int] = (0, 0)
    # sensors
    scan_age_s: float = math.inf
    odom_age_s: float = math.inf
    imu_age_s: float = math.inf
    gyro_z_rad_s: float = 0.0  # imu yaw rate (bias-corrected by the base driver)
    odom_pose: tuple[float, float, float] = (0.0, 0.0, 0.0)  # raw wheel odometry (odom frame), for calibration
    odom_velocity: tuple[float, float, float] = (0.0, 0.0, 0.0)  # raw wheel odometry twist (base_link)
    sonar_mm: list[int] = field(default_factory=lambda: [0xFFFF] * 8)
    # navigation
    nav_expected: bool = True  # False when no map is stored yet (odom only): boot does not wait for Nav2
    nav_ready: bool = False  # Nav2 action server available
    nav_result: NavResult = NavResult.NONE
    nav_message: str = ""
    pose: tuple[float, float, float] = (0.0, 0.0, 0.0)  # map frame
    pose_ok: bool = False  # map -> base_link transform available
    localization_score: float = 0.0  # 0..1
    velocity: tuple[float, float, float] = (0.0, 0.0, 0.0)  # base_link frame
    steering_rad: tuple[float, float] = (0.0, 0.0)
    path: list[tuple[float, float, float]] = field(default_factory=list)  # current plan, map frame
    scan_odom_ok: bool = True  # last LiDAR scan matched the one before (only robots with scan odometry)
    scan_odom_age_s: float = math.inf
    frontiers: list[Frontier] | None = None  # answer to find_frontiers for SLAM map number `frontier_map`
    frontier_map: int = 0
    dock_result: NavResult = NavResult.NONE  # docking / undocking action (Nav2 docking server)
    dock_message: str = ""
    # power
    battery_pct: float = 0.0
    battery_v: float = 0.0
    battery_a: float = 0.0
    charging: bool = False
    # vision (vision/health): camera -> frames arriving; camera -> detector backend ("hailo", "cpu", "mock", "none")
    camera_ok: dict[str, bool] = field(default_factory=dict)
    detector_backend: dict[str, str] = field(default_factory=dict)
    vision_age_s: float = math.inf
    person_age_s: float = math.inf  # since a camera last detected a person (blocks overtaking)
    camera_calib: dict[str, CameraReply] = field(default_factory=dict)  # camera -> last calibration answer

    @property
    def homed(self) -> bool:
        return self.homing_state == (HOMED, HOMED)

    @property
    def homing_failed(self) -> bool:
        return HOMING_FAILED in self.homing_state


class RobotPort(Protocol):
    """Actions on the robot. Each returns (accepted, message); long-running ones report progress via RobotView."""

    def set_motion_enabled(self, enabled: bool) -> tuple[bool, str]: ...
    def clear_faults(self) -> tuple[bool, str]: ...
    def home_steering(self) -> tuple[bool, str]: ...
    def send_teleop(self, vx: float, vy: float, wz: float) -> None: ...
    def navigate_to(self, x: float, y: float, theta: float) -> tuple[bool, str]: ...
    def follow_path(self, poses: list[tuple[float, float, float]], heading: bool = True) -> tuple[bool, str]: ...
    # ^ route lanes (agv_route); heading=False: position-only goal check
    def cancel_navigation(self) -> None: ...
    def dock(self, x: float, y: float, yaw: float) -> tuple[bool, str]: ...  # final docking from staging (map)
    def undock(self) -> tuple[bool, str]: ...
    def cancel_docking(self) -> None: ...
    def set_speed_limit(self, speed_m_s: float) -> None: ...
    def start_mapping(self) -> tuple[bool, str]: ...
    def stop_mapping(self, map_id: str, name: str, version: int) -> tuple[MapDoc | None, str]: ...
    def look_for_frontiers(self, params: ExploreParams) -> None: ...  # newest SLAM map; async, answer in the view
    def activate_map(self, doc: MapDoc) -> tuple[bool, str]: ...
    def reboot(self) -> tuple[bool, str]: ...
    def start_video(self, camera: str) -> tuple[bool, str]: ...  # (ok, stream path or error)
    def stop_video(self, camera: str) -> None: ...
    def apply_params(self, values: dict[str, float]) -> tuple[bool, str]: ...  # live base driver parameters
    def scan_points(self) -> list[tuple[float, float]]: ...  # latest LiDAR returns (x, y) in base_link
    def camera_calibration(self, camera: str, op: str) -> tuple[bool, str]: ...  # async; answer in the view


@dataclass
class FakeRobot:
    """In-memory RobotPort + view for tests: records calls, lets tests script the robot's reactions."""

    view: RobotView = field(default_factory=RobotView)
    calls: list[tuple[str, tuple[object, ...]]] = field(default_factory=list)
    teleop: tuple[float, float, float] = (0.0, 0.0, 0.0)
    speed_limit: float = 0.0
    mapping: bool = False
    active_map: str = ""
    nav_accept: bool = True
    paths: list[list[tuple[float, float, float]]] = field(default_factory=list)
    params: dict[str, float] = field(default_factory=dict)  # live base driver parameters applied
    scan: list[tuple[float, float]] = field(default_factory=list)
    camera_ops: list[tuple[str, str]] = field(default_factory=list)

    def _call(self, name: str, *args: object) -> None:
        self.calls.append((name, args))

    def called(self, name: str) -> int:
        return sum(1 for c in self.calls if c[0] == name)

    def set_motion_enabled(self, enabled: bool) -> tuple[bool, str]:
        self._call("set_motion_enabled", enabled)
        if not enabled:
            self.view.contactor_closed = False
        elif self.view.homed and not self.view.fault_bits and not self.view.estop_inputs:
            self.view.contactor_closed = True
        return True, "requested"

    def clear_faults(self) -> tuple[bool, str]:
        self._call("clear_faults")
        if not self.view.estop_inputs:
            self.view.fault_bits = 0
        return True, "sent"

    def home_steering(self) -> tuple[bool, str]:
        self._call("home_steering")
        return True, "homing requested"

    def send_teleop(self, vx: float, vy: float, wz: float) -> None:
        self.teleop = (vx, vy, wz)

    def navigate_to(self, x: float, y: float, theta: float) -> tuple[bool, str]:
        self._call("navigate_to", x, y, theta)
        if not self.nav_accept:
            return False, "goal rejected"
        self.view.nav_result = NavResult.ACTIVE
        return True, "goal sent"

    def follow_path(self, poses: list[tuple[float, float, float]], heading: bool = True) -> tuple[bool, str]:
        self._call("follow_path", len(poses), poses[-1] if poses else None, heading)
        if not self.nav_accept:
            return False, "path rejected"
        self.paths.append(poses)
        self.view.nav_result = NavResult.ACTIVE
        return True, "path sent"

    def dock(self, x: float, y: float, yaw: float) -> tuple[bool, str]:
        self._call("dock", x, y, yaw)
        self.view.dock_result = NavResult.ACTIVE
        return True, "docking"

    def undock(self) -> tuple[bool, str]:
        self._call("undock")
        self.view.dock_result = NavResult.ACTIVE
        return True, "undocking"

    def cancel_docking(self) -> None:
        self._call("cancel_docking")
        if self.view.dock_result is NavResult.ACTIVE:
            self.view.dock_result = NavResult.CANCELLED

    def cancel_navigation(self) -> None:
        self._call("cancel_navigation")
        if self.view.nav_result is NavResult.ACTIVE:
            self.view.nav_result = NavResult.CANCELLED

    def set_speed_limit(self, speed_m_s: float) -> None:
        self.speed_limit = speed_m_s

    def start_mapping(self) -> tuple[bool, str]:
        self._call("start_mapping")
        self.mapping = True
        return True, "SLAM started"

    def look_for_frontiers(self, params: ExploreParams) -> None:
        self._call("look_for_frontiers")

    def stop_mapping(self, map_id: str, name: str, version: int) -> tuple[MapDoc | None, str]:
        self._call("stop_mapping", map_id, version)
        self.mapping = False
        img = encode_gray_png(4, 3, bytes([254] * 12))
        doc = MapDoc(map_id=map_id, version=version, name=name, resolution_m=0.05, width=4, height=3,
                     image_png=img).with_checksum()
        return doc, "saved"

    def activate_map(self, doc: MapDoc) -> tuple[bool, str]:
        self._call("activate_map", doc.map_id)
        self.active_map = doc.map_id
        return True, "localizing on map"

    def reboot(self) -> tuple[bool, str]:
        self._call("reboot")
        return False, "reboot needs host integration (deploy/pi, P4.3)"

    def start_video(self, camera: str) -> tuple[bool, str]:
        self._call("start_video", camera)
        if not self.view.camera_ok.get(camera, False):
            return False, f"camera {camera} has no frames"
        return True, f"agv_07_{camera}"

    def stop_video(self, camera: str) -> None:
        self._call("stop_video", camera)

    def apply_params(self, values: dict[str, float]) -> tuple[bool, str]:
        self._call("apply_params", dict(values))
        self.params.update(values)
        return True, "requested"

    def scan_points(self) -> list[tuple[float, float]]:
        return list(self.scan)

    def camera_calibration(self, camera: str, op: str) -> tuple[bool, str]:
        self.camera_ops.append((camera, op))
        return True, "requested"
