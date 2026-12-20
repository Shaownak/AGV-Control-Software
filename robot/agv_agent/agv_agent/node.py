"""ROS 2 node `agv_agent`: AgentCore + FleetBridge on top of the robot's ROS graph (namespace /agv_<id>/).

Subscribes: base_status, odom, imu, scan, sonar, battery, steering_state, plan, amcl_pose, map (latest SLAM map).
Publishes:  status (agv_interfaces/AgvStatus, read by the base driver for the Mega heartbeat), cmd_vel_teleop,
            speed_limit (nav2_msgs/SpeedLimit), initialpose.
Uses:       base driver services (motion_enable, clear_faults, home_steering), Nav2 navigate_to_pose (map goals),
            Nav2 follow_path (route lanes from agv_route), docking server dock_robot / undock_robot (P3.4),
            TF map->base_link.
Supervises: the navigation launch (slam / localization / odom_only), see nav_supervisor.py.
Peers:      /fleet/peers (agv_interfaces/PeerState, 10 Hz) and /fleet/locks/{request,grant,release} (shared by all
            AGVs over rmw_zenoh, no namespace) carry agv_traffic's messages (docs/traffic_protocol.md).

Persistent data (`data_dir`, the Pi's /var/lib/fcs): config store, map_server files, last pose (so localization
starts where the AGV stopped, PC not needed).
"""

from __future__ import annotations

import json
import math
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

import rclpy
from action_msgs.msg import GoalStatus
from agv_route.battery import BatteryParams
from agv_traffic.messages import LockAck, LockGrant, LockRelease, LockRequest, Outgoing, OvertakePhase, PeerState
from fleet_api.journal import Journal
from fleet_api.limits import SafetyLimits
from fleet_api.maps import MapDoc
from fleet_api.models import AgvState, DetectionsMsg, LiveMapMsg
from fleet_api.session import ZenohSettings
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped, Twist
from lifecycle_msgs.msg import State
from lifecycle_msgs.srv import GetState
from nav2_msgs.action import DockRobot, FollowPath, NavigateToPose, UndockRobot
from nav2_msgs.msg import SpeedLimit
from nav_msgs.msg import OccupancyGrid, Odometry
from nav_msgs.msg import Path as PathMsg
from rcl_interfaces.srv import SetParameters
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import BatteryState, Imu, LaserScan
from std_msgs.msg import Bool
from std_srvs.srv import SetBool, Trigger
from tf2_ros import Buffer, TransformException, TransformListener
from vision_msgs.msg import Detection2DArray

from agv_interfaces.msg import AgvStatus as AgvStatusMsg
from agv_interfaces.msg import BaseStatus, SonarArray, SteeringState, ZoneLockGrant, ZoneLockRelease, ZoneLockRequest
from agv_interfaces.msg import HealthReport as VisionHealth
from agv_interfaces.msg import LockAck as LockAckMsg
from agv_interfaces.msg import PeerState as PeerStateMsg
from agv_interfaces.srv import HomeSteering

from .bridge import BridgeRates, FleetBridge
from .calibration import parse_reply
from .config_store import ConfigStore
from .convert import detections_to_msg, localization_score, quaternion_yaw, scan_to_msg, sonar_to_msg
from .core import AgentCore, AgentParams
from .frontier import ExploreParams, find_frontiers
from .link import LinkMonitor
from .maps import grid_to_live_map, grid_to_mapdoc, write_map_server_files
from .nav_supervisor import NavLaunch, NavSupervisor, ros2_launch_command
from .robot import NavResult, RobotView
from .system_health import SystemMonitor

LOOP_HZ = 20.0
POSE_SAVE_PERIOD_S = 2.0
INITIAL_POSE_RETRY_S = 1.0
INITIAL_POSE_GIVE_UP_S = 60.0
CHARGING_CURRENT_A = 0.2
STATE_CODES = {s: i for i, s in enumerate(["BOOTING", "HOMING", "IDLE", "RUNNING_MISSION", "MANUAL", "PAUSED",
                                           "CHARGING", "ESTOP", "FAULT", "OFFLINE"])}
STATE_NAMES = {i: s for s, i in STATE_CODES.items()}


def _stamp_s(t: Any) -> float:
    return float(t.sec) + float(t.nanosec) * 1e-9


def _to_time(msg_time: Any, t: float) -> Any:
    msg_time.sec, msg_time.nanosec = int(t), int((t - int(t)) * 1e9)
    return msg_time


def peer_from_ros(m: Any) -> PeerState:
    return PeerState(
        agv_id=int(m.agv_id), stamp=_stamp_s(m.stamp), x=m.pose.x, y=m.pose.y, theta=m.pose.theta,
        vx=m.velocity.linear.x, vy=m.velocity.linear.y, state=STATE_NAMES.get(int(m.state.value), "FAULT"),
        current_lane=m.current_lane, next_lanes=list(m.next_lanes), holding_locks=list(m.holding_locks),
        requested_locks=list(m.requested_locks), loaded=bool(m.loaded), speed_limit_m_s=float(m.speed_limit_m_s),
        overtake_phase=OvertakePhase(int(m.overtake_phase)) if int(m.overtake_phase) <= 7 else OvertakePhase.NONE,
        overtaking_agv_id=int(m.overtaking_agv_id),
        acks=[LockAck(int(a.agv_id), a.zone_id, int(a.request_seq)) for a in m.acks],
        roster_version=int(m.roster_version))


def peer_to_ros(p: PeerState) -> Any:
    m = PeerStateMsg()
    _to_time(m.stamp, p.stamp)
    m.agv_id = p.agv_id
    m.pose.x, m.pose.y, m.pose.theta = p.x, p.y, p.theta
    m.velocity.linear.x, m.velocity.linear.y = p.vx, p.vy
    m.state.value = STATE_CODES.get(p.state, STATE_CODES["FAULT"])
    m.current_lane, m.next_lanes = p.current_lane, list(p.next_lanes)
    m.holding_locks, m.requested_locks = list(p.holding_locks), list(p.requested_locks)
    m.loaded, m.speed_limit_m_s = p.loaded, float(p.speed_limit_m_s)
    m.overtake_phase, m.overtaking_agv_id = int(p.overtake_phase), p.overtaking_agv_id
    acks = []
    for a in p.acks:
        am = LockAckMsg()
        am.agv_id, am.zone_id, am.request_seq = a.agv_id, a.zone_id, a.request_seq
        acks.append(am)
    m.acks, m.roster_version = acks, p.roster_version
    return m


class RosRobot:
    """RobotPort on ROS. Methods may be called from Zenoh threads: they only publish, call services/actions
    asynchronously (thread-safe in rclpy) or hand slow work (navigation restarts) to a worker thread."""

    def __init__(self, node: AgentNode) -> None:
        self.n = node
        self._goal_handle: Any = None
        self._goal_gen = 0
        self.nav_result = NavResult.NONE
        self.nav_message = ""
        self._dock_handle: Any = None
        self._dock_gen = 0
        self.dock_result = NavResult.NONE
        self.dock_message = ""

    # ---- base driver ---------------------------------------------------------------------------
    def _call(self, client: Any, request: Any, what: str) -> tuple[bool, str]:
        if not client.service_is_ready():
            return False, f"{what}: base driver service not available"
        client.call_async(request)
        return True, f"{what} requested"

    def set_motion_enabled(self, enabled: bool) -> tuple[bool, str]:
        return self._call(self.n.cli_enable, SetBool.Request(data=enabled), "enable" if enabled else "disable")

    def clear_faults(self) -> tuple[bool, str]:
        return self._call(self.n.cli_clear, Trigger.Request(), "fault clear")

    def home_steering(self) -> tuple[bool, str]:
        return self._call(self.n.cli_home, HomeSteering.Request(module_mask=3), "homing")

    def send_teleop(self, vx: float, vy: float, wz: float) -> None:
        msg = Twist()
        msg.linear.x, msg.linear.y, msg.angular.z = float(vx), float(vy), float(wz)
        self.n.pub_teleop.publish(msg)

    def set_speed_limit(self, speed_m_s: float) -> None:
        self.n.pub_speed.publish(SpeedLimit(
            percentage=False, speed_limit=min(float(speed_m_s), float(self.n.p["auto_max_speed_m_s"]))))

    # ---- navigation ----------------------------------------------------------------------------
    def _pose(self, x: float, y: float, theta: float) -> PoseStamped:
        ps = PoseStamped()
        ps.header.frame_id = "map"
        ps.header.stamp = self.n.get_clock().now().to_msg()
        ps.pose.position.x, ps.pose.position.y = float(x), float(y)
        ps.pose.orientation.z, ps.pose.orientation.w = math.sin(theta / 2), math.cos(theta / 2)
        return ps

    def _send(self, client: Any, goal: Any) -> None:
        # A new goal supersedes the previous one (Nav2 preempts it; its late result is ignored by generation).
        self._goal_gen += 1
        gen = self._goal_gen
        self.nav_result, self.nav_message = NavResult.ACTIVE, ""
        client.send_goal_async(goal).add_done_callback(lambda f: self._on_accepted(f, gen))

    def navigate_to(self, x: float, y: float, theta: float) -> tuple[bool, str]:
        if not self.n.nav_client.server_is_ready():
            return False, "navigation is not running"
        goal = NavigateToPose.Goal()
        goal.pose = self._pose(x, y, theta)
        self._send(self.n.nav_client, goal)
        return True, "goal sent"

    def follow_path(self, poses: list[tuple[float, float, float]], heading: bool = True) -> tuple[bool, str]:
        """Drive along a route path (lanes) with the Nav2 controller only: no free planning off the lanes."""
        if not self.n.follow_client.server_is_ready():
            return False, "controller (follow_path) is not running"
        goal = FollowPath.Goal()
        goal.path.header.frame_id = "map"
        goal.path.header.stamp = self.n.get_clock().now().to_msg()
        goal.path.poses = [self._pose(x, y, t) for x, y, t in poses]
        goal.controller_id = self.n.p["follow_controller_id"]
        goal.goal_checker_id = self.n.p["follow_goal_checker_id" if heading else "follow_position_checker_id"]
        self._send(self.n.follow_client, goal)
        return True, "path sent"

    def _on_accepted(self, fut: Any, gen: int) -> None:
        handle = fut.result()
        if gen != self._goal_gen:
            if handle.accepted:
                handle.cancel_goal_async()  # superseded while being accepted
            return
        if not handle.accepted:
            self.nav_result, self.nav_message = NavResult.FAILED, "goal rejected by Nav2"
            return
        self._goal_handle = handle
        handle.get_result_async().add_done_callback(lambda f: self._on_result(f, gen))

    def _on_result(self, fut: Any, gen: int) -> None:
        if gen != self._goal_gen:
            return
        status = fut.result().status
        self._goal_handle = None
        if status == GoalStatus.STATUS_SUCCEEDED:
            self.nav_result = NavResult.SUCCEEDED
        elif status == GoalStatus.STATUS_CANCELED:
            self.nav_result = NavResult.CANCELLED
        else:
            self.nav_result, self.nav_message = NavResult.FAILED, f"Nav2 status {status}"

    def cancel_navigation(self) -> None:
        self._goal_gen += 1
        if self._goal_handle is not None:
            self._goal_handle.cancel_goal_async()
            self._goal_handle = None
        if self.nav_result is NavResult.ACTIVE:
            self.nav_result = NavResult.CANCELLED

    # ---- docking (opennav_docking) ---------------------------------------------------------------
    def _send_dock(self, client: Any, goal: Any) -> tuple[bool, str]:
        if not client.server_is_ready():
            return False, "docking server is not running"
        self._dock_gen += 1
        gen = self._dock_gen
        self.dock_result, self.dock_message = NavResult.ACTIVE, ""

        def accepted(fut: Any) -> None:
            handle = fut.result()
            if gen != self._dock_gen:
                if handle.accepted:
                    handle.cancel_goal_async()
                return
            if not handle.accepted:
                self.dock_result, self.dock_message = NavResult.FAILED, "goal rejected by the docking server"
                return
            self._dock_handle = handle
            handle.get_result_async().add_done_callback(lambda f: done(f))

        def done(fut: Any) -> None:
            if gen != self._dock_gen:
                return
            res = fut.result()
            self._dock_handle = None
            if res.status == GoalStatus.STATUS_SUCCEEDED and res.result.success:
                self.dock_result = NavResult.SUCCEEDED
            elif res.status == GoalStatus.STATUS_CANCELED:
                self.dock_result = NavResult.CANCELLED
            else:
                code = getattr(res.result, "error_code", 0)
                msg = getattr(res.result, "error_msg", "") or f"status {res.status}"
                self.dock_result, self.dock_message = NavResult.FAILED, f"error {code}: {msg}"

        client.send_goal_async(goal).add_done_callback(accepted)
        return True, "sent"

    def dock(self, x: float, y: float, yaw: float) -> tuple[bool, str]:
        goal = DockRobot.Goal()
        goal.use_dock_id = False
        goal.dock_pose = self._pose(x, y, yaw)
        goal.dock_type = self.n.p["dock_type"]
        goal.navigate_to_staging_pose = False  # agv_route drove the lanes to the staging pose
        return self._send_dock(self.n.dock_client, goal)

    def undock(self) -> tuple[bool, str]:
        goal = UndockRobot.Goal()
        goal.dock_type = self.n.p["dock_type"]
        return self._send_dock(self.n.undock_client, goal)

    def cancel_docking(self) -> None:
        self._dock_gen += 1
        if self._dock_handle is not None:
            self._dock_handle.cancel_goal_async()
            self._dock_handle = None
        if self.dock_result is NavResult.ACTIVE:
            self.dock_result = NavResult.CANCELLED

    # ---- maps ----------------------------------------------------------------------------------
    def start_mapping(self) -> tuple[bool, str]:
        self.n.latest_map = None
        self.n.map_run += 1
        self.n.switch_navigation(NavLaunch("slam"))
        return True, "SLAM starting"

    def stop_mapping(self, map_id: str, name: str, version: int) -> tuple[MapDoc | None, str]:
        grid = self.n.latest_map
        if grid is None:
            return None, "no SLAM map received yet (drive around first)"
        info = grid.info
        if abs(quaternion_yaw(info.origin.orientation.x, info.origin.orientation.y, info.origin.orientation.z,
                              info.origin.orientation.w)) > 1e-6:
            return None, "rotated SLAM map origins are not supported"
        try:
            doc = grid_to_mapdoc(map_id, version, name, info.width, info.height, info.resolution,
                                 info.origin.position.x, info.origin.position.y, grid.data)
        except ValueError as exc:
            return None, f"map conversion failed: {exc}"
        return doc, "saved"

    def look_for_frontiers(self, params: ExploreParams) -> None:
        self.n.look_for_frontiers(params)

    def activate_map(self, doc: MapDoc) -> tuple[bool, str]:
        yaml_path = write_map_server_files(doc, self.n.data_dir / "maps")
        self.n.initial_pose = self.n.view.pose if self.n.view.pose_ok else self.n.remembered_pose(doc.map_id)
        self.n.active_map_id = doc.map_id
        self.n.switch_navigation(NavLaunch("localization", str(yaml_path)))
        return True, "localization starting"

    def reboot(self) -> tuple[bool, str]:
        return False, "reboot needs host integration (deploy/pi, P4.3)"

    # ---- video (agv_vision camera_<name>/stream) -----------------------------------------------
    def start_video(self, camera: str) -> tuple[bool, str]:
        client = self.n.cli_stream.get(camera)
        if client is None or not client.service_is_ready():
            return False, f"vision node not running for camera {camera}"
        if not self.n.view.camera_ok.get(camera, False):
            return False, f"camera {camera} has no frames"
        client.call_async(SetBool.Request(data=True))  # start or keepalive
        return True, f"agv_{self.n.agv_id:02d}_{camera}"

    def stop_video(self, camera: str) -> None:
        client = self.n.cli_stream.get(camera)
        if client is not None and client.service_is_ready():
            client.call_async(SetBool.Request(data=False))

    # ---- tuning and calibration (P3.6) ---------------------------------------------------------------
    def apply_params(self, values: dict[str, float]) -> tuple[bool, str]:
        """Set live calibration parameters on the running base driver (it validates them again)."""
        client = self.n.cli_base_params
        if not client.service_is_ready():
            return False, "base driver parameter service not available"
        req = SetParameters.Request()
        req.parameters = [Parameter(k, value=float(v)).to_parameter_msg() for k, v in values.items()]
        fut = client.call_async(req)

        def done(f: Any) -> None:
            res = f.result()
            bad = [r.reason for r in (res.results if res else []) if not r.successful]
            log = self.n.get_logger()
            if res is None or bad:
                log.error(f"live parameters refused by the base driver: {bad or 'no answer'}")
            else:
                log.info(f"live parameters applied: {sorted(values)}")

        fut.add_done_callback(done)
        return True, "requested"

    def scan_points(self) -> list[tuple[float, float]]:
        return self.n.scan_points()

    def camera_calibration(self, camera: str, op: str) -> tuple[bool, str]:
        client = self.n.cli_calib.get((camera, op))
        if client is None or not client.service_is_ready():
            return False, f"vision calibration service for camera {camera} not available"
        fut = client.call_async(Trigger.Request())

        def done(f: Any) -> None:
            res = f.result()
            with self.n.lock:
                self.n.calib_seq += 1
                ok, msg = (bool(res.success), str(res.message)) if res is not None else (False, "no answer")
                self.n.view.camera_calib[camera] = parse_reply(self.n.calib_seq, op, ok, msg)

        fut.add_done_callback(done)
        return True, "requested"


class AgentNode(Node):
    def __init__(self) -> None:
        super().__init__("agv_agent")
        p = self._params()
        self.p = p
        self.agv_id = int(p["agv_id"])
        self.data_dir = Path(p["data_dir"])
        self.lock = threading.RLock()
        self.view = RobotView()
        self.latest_map: OccupancyGrid | None = None
        self.map_run = 0  # counts mapping runs: an answer about an earlier run's map is dropped
        self.map_no = 0  # counts received maps
        self._frontier_job: Future[None] | None = None
        self._live_map: LiveMapMsg | None = None  # encoded, not sent yet
        self._live_job: Future[None] | None = None
        self._live_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="live-map")
        self.active_map_id = ""
        self.initial_pose: tuple[float, float, float] | None = None
        self._initial_pose_since = 0.0
        self._last: dict[str, float] = {}
        self._msgs: dict[str, Any] = {}
        self._laser_yaw: float | None = None
        self._scan_seen = 0.0
        self._next_pose_save = 0.0
        self._next_sample = 0.0
        self._sample = None
        self.monitor = SystemMonitor(str(self.data_dir))
        self.link_monitor = LinkMonitor(list(p["wired_interfaces"]), list(p["wifi_interfaces"]))
        sim_time = bool(self.get_parameter("use_sim_time").value)
        nav_args = [*(a for a in p["nav_args"] if a), f"use_sim_time:={str(sim_time).lower()}"]
        self.nav = NavSupervisor(lambda nl: ros2_launch_command(self.agv_id, nl, bool(p["autonomy"]), nav_args),
                                 log_path=str(self.data_dir / "logs" / "navigation.log"))
        (self.data_dir / "logs").mkdir(parents=True, exist_ok=True)

        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self.robot = RosRobot(self)
        limits = SafetyLimits(max_speed_m_s=p["max_speed_m_s"], manual_max_speed_m_s=p["manual_max_speed_m_s"])
        self.core = AgentCore(self.agv_id, self.robot, ConfigStore(self.data_dir / "config"), time.time(),
                              AgentParams(name=p["name"], simulated=p["simulated"],
                                          boot_timeout_s=p["boot_timeout_s"],
                                          lidar_fitted=bool(p["lidar_fitted"]), autonomy=bool(p["autonomy"]),
                                          scan_odometry=bool(p["scan_odometry"]),
                                          explore=ExploreParams(clearance_m=float(p["explore_clearance_m"])),
                                          capabilities=tuple(c for c in p["capabilities"] if c),
                                          cameras=tuple(c for c in p["cameras"] if c),
                                          expect_hailo=bool(p["expect_hailo"]), video_host=p["video_host"],
                                          video_port=int(p["video_port"]),
                                          traffic_mode=p["traffic_mode"],
                                          roster=tuple(int(i) for i in p["roster"] if int(i) > 0),
                                          camera_hfov_rad=float(p["camera_hfov_rad"]),
                                          battery=BatteryParams(
                                              auto_charge=bool(p["auto_charge"]),
                                              auto_charge_below_pct=float(p["auto_charge_below_pct"]),
                                              auto_charge_resume_pct=float(p["auto_charge_resume_pct"]),
                                              auto_charge_quiet_s=float(p["auto_charge_quiet_s"]),
                                              min_start_pct=float(p["min_start_pct"]))), limits,
                              journal=Journal(self.data_dir / "journal"))
        settings = ZenohSettings(mode=p["zenoh_mode"], listen=list(p["zenoh_listen"]),
                                 connect=list(p["zenoh_connect"]), multicast_scouting=p["zenoh_multicast"])
        self.bridge = FleetBridge(self.core, settings, self.lock, BridgeRates(loop_hz=LOOP_HZ))

        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                             reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(BaseStatus, "base_status", lambda m: self._store("base", m), 10)
        self.create_subscription(Odometry, "odom", lambda m: self._store("odom", m), 10)
        self.create_subscription(Odometry, "odometry/filtered", lambda m: self._store("odom_f", m), 10)
        self.create_subscription(Imu, "imu", lambda m: self._store("imu", m), qos_profile_sensor_data)
        self.create_subscription(LaserScan, "scan", lambda m: self._store("scan", m), qos_profile_sensor_data)
        self.create_subscription(SonarArray, "sonar", lambda m: self._store("sonar", m), qos_profile_sensor_data)
        self.create_subscription(BatteryState, "battery", lambda m: self._store("battery", m), 10)
        self.create_subscription(SteeringState, "steering_state", lambda m: self._store("steer", m), 10)
        self.create_subscription(PathMsg, "plan", lambda m: self._store("plan", m), 10)
        self.create_subscription(PoseWithCovarianceStamped, "amcl_pose", lambda m: self._store("amcl", m), 10)
        self.create_subscription(Bool, "odom_scan_ok", lambda m: self._store("scan_odom", m), 10)
        self.create_subscription(OccupancyGrid, "map", self._on_map, latched)
        self.pub_teleop = self.create_publisher(Twist, "cmd_vel_teleop", 10)
        self.pub_speed = self.create_publisher(SpeedLimit, "speed_limit", latched)
        self.pub_status = self.create_publisher(AgvStatusMsg, "status", 10)
        self.pub_initial = self.create_publisher(PoseWithCovarianceStamped, "initialpose", 10)
        self.cli_enable = self.create_client(SetBool, "motion_enable")
        self.cli_clear = self.create_client(Trigger, "clear_faults")
        self.cli_home = self.create_client(HomeSteering, "home_steering")
        self.cli_base_params = self.create_client(SetParameters, "base_driver/set_parameters")
        cams = [c for c in p["cameras"] if c]
        self.cli_calib = {(c, op): self.create_client(Trigger, f"camera_{c}/calib_{op}")
                          for c in cams for op in ("capture", "solve", "reset")}
        self.calib_seq = 0
        self.cli_stream = {c: self.create_client(SetBool, f"camera_{c}/stream") for c in cams}
        for c in cams:
            self.create_subscription(Detection2DArray, f"camera_{c}/detections",
                                     lambda m, cam=c: self._store(f"det_{cam}", m), 10)
        self.create_subscription(VisionHealth, "vision/health", lambda m: self._store("vision", m), 10)
        self._person_t = -math.inf
        # Traffic between AGVs: shared topics (absolute names, no namespace).
        peers_qos = QoSProfile(depth=20, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.pub_peer = self.create_publisher(PeerStateMsg, "/fleet/peers", peers_qos)
        self.pub_lock_req = self.create_publisher(ZoneLockRequest, "/fleet/locks/request", 50)
        self.pub_lock_grant = self.create_publisher(ZoneLockGrant, "/fleet/locks/grant", 50)
        self.pub_lock_rel = self.create_publisher(ZoneLockRelease, "/fleet/locks/release", 50)
        self.create_subscription(PeerStateMsg, "/fleet/peers", self._on_peer, peers_qos)
        self.create_subscription(ZoneLockRequest, "/fleet/locks/request", self._on_lock_req, 50)
        self.create_subscription(ZoneLockGrant, "/fleet/locks/grant", self._on_lock_grant, 50)
        self.create_subscription(ZoneLockRelease, "/fleet/locks/release", self._on_lock_rel, 50)
        self._det_sent: dict[str, float] = {}
        self.nav_client = ActionClient(self, NavigateToPose, "navigate_to_pose")
        self.follow_client = ActionClient(self, FollowPath, "follow_path")
        self.dock_client = ActionClient(self, DockRobot, "dock_robot")
        self.undock_client = ActionClient(self, UndockRobot, "undock_robot")
        # The action server exists before bt_navigator is active (an inactive one rejects goals): poll its state.
        self.cli_bt_state = self.create_client(GetState, "bt_navigator/get_state")
        self._bt_active = False
        self._next_bt_poll = 0.0

        self._start_navigation(p["initial_nav_mode"])
        self.bridge.start()
        self.create_timer(1.0 / LOOP_HZ, self._tick)
        self.get_logger().info(f"agent for AGV {self.agv_id} up (data {self.data_dir})")

    # ---- parameters ----------------------------------------------------------------------------
    def _params(self) -> dict[str, Any]:
        defaults: dict[str, Any] = {
            "agv_id": 1, "name": "", "data_dir": "/data", "simulated": False,
            "initial_nav_mode": "auto",  # auto = localization on the stored map, else odom_only; or slam
            "boot_timeout_s": 90.0, "max_speed_m_s": 0.5, "manual_max_speed_m_s": 0.3, "sonar_max_range_m": 4.0,
            "laser_frame": "laser", "manage_navigation": True,
            "lidar_fitted": True,  # False on a test bot without LiDAR (docs/testbot.md): no LIDAR-FAIL
            "autonomy": True,  # False on the test bot: no Nav2, goals and missions are refused
            "auto_max_speed_m_s": 0.5,  # speed limits sent to Nav2 never exceed this (test bot: 0.15)
            "scan_odometry": False,  # movement comes from the LiDAR (agv_navigation scan_odometry node)
            "nav_args": [""],  # more arguments for navigation.launch.py, e.g. "profile:=testbot"
            "explore_clearance_m": 0.35,  # auto mapping: robot centre to obstacles at the places it drives to
            "capabilities": ["swerve", "teleop", "slam", "nav2", "collision_monitor", "sonar", "vision"],
            "zenoh_mode": "peer", "zenoh_listen": [""], "zenoh_connect": [""], "zenoh_multicast": True,
            "wired_interfaces": ["eth0"], "wifi_interfaces": ["wlan0"],  # TODO(hardware): Pi interface names
            "cameras": ["front", "rear"], "camera_width": 1280, "camera_height": 720,  # must match agv_vision
            "expect_hailo": False, "video_host": "", "video_port": 8889,
            # peer = zone locks through agv_traffic (P3.3; until it runs no zone is granted), solo = only AGV on site
            "traffic_mode": "peer",
            "roster": [0],  # site roster until the PC publishes one (simulation); [0] = none (ROS needs a typed list)
            "follow_controller_id": "FollowPath", "follow_goal_checker_id": "general_goal_checker",  # nav2.yaml
            "follow_position_checker_id": "position_goal_checker",
            "dock_type": "simple_charging_dock",  # docking server plugin (nav2.yaml)
            "camera_hfov_rad": 1.047,  # TODO(hardware): C260 horizontal field of view (detection-rule bearings)
            # battery policy (agv_route.battery.BatteryParams)
            "auto_charge": True, "auto_charge_below_pct": 25.0, "auto_charge_resume_pct": 80.0,
            "auto_charge_quiet_s": 60.0, "min_start_pct": 10.0,
        }
        out = {k: self.declare_parameter(k, v).value for k, v in defaults.items()}
        for k in ("zenoh_listen", "zenoh_connect"):  # ROS cannot declare an empty string array by default value
            out[k] = [e for e in out[k] if e]
        if out["traffic_mode"] not in ("peer", "solo"):
            raise ValueError("traffic_mode must be peer or solo")
        if out["initial_nav_mode"] not in ("auto", "slam", "odom_only"):
            raise ValueError("initial_nav_mode must be auto, slam or odom_only")
        return out

    # ---- navigation ----------------------------------------------------------------------------
    def _start_navigation(self, mode: str) -> None:
        if not self.p["manage_navigation"]:
            self.view.nav_expected = True
            return
        doc = self.core.startup_map() if mode == "auto" else None
        if doc is not None:
            self.robot.activate_map(doc)
        elif mode == "slam":
            self.core.mapping = True
            self.switch_navigation(NavLaunch("slam"))
        else:
            self.switch_navigation(NavLaunch("odom_only"))

    def _poll_bt_state(self, now_mono: float) -> None:
        if now_mono < self._next_bt_poll:
            return
        self._next_bt_poll = now_mono + 1.0
        if not self.cli_bt_state.service_is_ready():
            self._bt_active = False
            return

        def done(fut: Any) -> None:
            res = fut.result()
            self._bt_active = res is not None and res.current_state.id == State.PRIMARY_STATE_ACTIVE

        self.cli_bt_state.call_async(GetState.Request()).add_done_callback(done)

    def switch_navigation(self, launch: NavLaunch) -> None:
        self._bt_active = False
        self.view.nav_expected = launch.mode != "odom_only" and bool(self.p["autonomy"])
        if not self.p["manage_navigation"]:
            self.get_logger().warn(f"manage_navigation=false: not switching to {launch.mode}")
            return
        self._initial_pose_since = time.monotonic()
        threading.Thread(target=self.nav.start, args=(launch,), daemon=True, name="nav-switch").start()

    def remembered_pose(self, map_id: str) -> tuple[float, float, float] | None:
        try:
            data = json.loads((self.data_dir / "state" / "last_pose.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if data.get("map_id") != map_id:
            return None
        return float(data["x"]), float(data["y"]), float(data["theta"])

    def _save_pose(self, now: float) -> None:
        if now < self._next_pose_save or not self.view.pose_ok or not self.active_map_id or self.core.mapping:
            return
        self._next_pose_save = now + POSE_SAVE_PERIOD_S
        x, y, t = self.view.pose
        path = self.data_dir / "state" / "last_pose.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"map_id": self.active_map_id, "x": x, "y": y, "theta": t}), encoding="utf-8")
        tmp.replace(path)

    def _publish_initial_pose(self, now_mono: float) -> None:
        """AMCL needs a start pose: send the remembered one until AMCL reports a pose."""
        if self.initial_pose is None:
            return
        if "amcl" in self._last and self._last["amcl"] > self._initial_pose_since:
            self.initial_pose = None
            return
        if now_mono - self._initial_pose_since > INITIAL_POSE_GIVE_UP_S:
            self.get_logger().warn("AMCL did not accept the initial pose; set it from the PC")
            self.initial_pose = None
            return
        if now_mono - self._last.get("initialpose_sent", 0.0) < INITIAL_POSE_RETRY_S:
            return
        self._last["initialpose_sent"] = now_mono
        x, y, t = self.initial_pose
        msg = PoseWithCovarianceStamped()
        msg.header.frame_id = "map"
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.pose.pose.position.x, msg.pose.pose.position.y = x, y
        msg.pose.pose.orientation.z, msg.pose.pose.orientation.w = math.sin(t / 2), math.cos(t / 2)
        msg.pose.covariance[0] = msg.pose.covariance[7] = 0.05
        msg.pose.covariance[35] = 0.03
        self.pub_initial.publish(msg)

    # ---- inputs --------------------------------------------------------------------------------
    def _store(self, key: str, msg: Any) -> None:
        self._msgs[key] = msg
        self._last[key] = time.monotonic()

    def _on_map(self, msg: OccupancyGrid) -> None:
        self.latest_map = msg
        self.map_no += 1
        self._last["map"] = time.monotonic()
        if self.core.mapping and (self._live_job is None or self._live_job.done()):
            # Encoded on a worker thread: a large hall must not delay the 20 Hz loop.
            self._live_job = self._live_pool.submit(self._encode_live_map, msg)

    def look_for_frontiers(self, params: ExploreParams) -> None:
        """Auto mapping: unexplored edges of the newest map, computed on the worker thread (up to a second on a Pi)."""
        msg, v = self.latest_map, self.view
        if msg is None or not v.pose_ok or (self._frontier_job is not None and not self._frontier_job.done()):
            return
        if v.frontiers is not None and v.frontier_map == self.map_no:
            return
        self._frontier_job = self._live_pool.submit(self._find_frontiers, msg, self.map_no, self.map_run,
                                                    (v.pose[0], v.pose[1]), params)

    def _find_frontiers(self, msg: OccupancyGrid, number: int, run: int, robot: tuple[float, float],
                        params: ExploreParams) -> None:
        i = msg.info
        try:
            found = find_frontiers(msg.data, i.width, i.height, i.resolution,
                                   (i.origin.position.x, i.origin.position.y), robot, params)
        except Exception as exc:  # a worker thread would swallow it; auto mapping then times out
            self.get_logger().error(f"auto mapping: map not usable: {exc}")
            return
        with self.lock:
            if run == self.map_run:
                self.view.frontiers, self.view.frontier_map = found, number

    def _encode_live_map(self, msg: OccupancyGrid) -> None:
        i = msg.info
        try:
            self._live_map = grid_to_live_map(self.agv_id, time.time(), i.width, i.height, i.resolution,
                                              i.origin.position.x, i.origin.position.y, msg.data)
        except ValueError as exc:
            self.get_logger().warning(f"live map not sent: {exc}")

    def _take_live_map(self) -> LiveMapMsg | None:
        out, self._live_map = self._live_map, None
        return out if self.core.mapping else None

    def _age(self, key: str, now: float) -> float:
        t = self._last.get(key)
        return math.inf if t is None else now - t

    def _refresh_view(self, now: float) -> None:
        v, m = self.view, self._msgs
        v.base_age_s = self._age("base", now)
        if (b := m.get("base")) is not None:
            v.base_link_ready = b.link_state == BaseStatus.LINK_READY and b.status_fresh
            v.base_link_fault = b.link_fault_reason
            v.contactor_closed = b.contactor_closed
            v.fault_bits = int(b.fault_bits)
            v.estop_inputs = int(b.estop_inputs)
            v.homing_state = (int(b.homing_state[0]), int(b.homing_state[1]))
            v.motor_faults = (int(b.motor_faults[0]), int(b.motor_faults[1]))
        v.scan_age_s, v.odom_age_s, v.imu_age_s = self._age("scan", now), self._age("odom", now), self._age("imu", now)
        if (so := m.get("scan_odom")) is not None:
            v.scan_odom_ok, v.scan_odom_age_s = bool(so.data), self._age("scan_odom", now)
        if (s := m.get("sonar")) is not None:
            v.sonar_mm = [0 if not math.isfinite(r) else round(r * 1000) for r in s.range_m]
        v.nav_ready = self._bt_active and self.nav_client.server_is_ready()
        v.nav_result, v.nav_message = self.robot.nav_result, self.robot.nav_message
        v.dock_result, v.dock_message = self.robot.dock_result, self.robot.dock_message
        try:
            tf = self.tf_buffer.lookup_transform("map", "base_link", Time())
            q = tf.transform.rotation
            v.pose = (tf.transform.translation.x, tf.transform.translation.y, quaternion_yaw(q.x, q.y, q.z, q.w))
            v.pose_ok = True
        except TransformException:
            v.pose_ok = False
        # Score only from the current navigation run: AMCL poses from before the last switch don't count.
        amcl_fresh = self._last.get("amcl", -math.inf) > self._initial_pose_since
        if self.core.mapping:
            v.localization_score = 1.0 if v.pose_ok else 0.0
        elif (a := m.get("amcl")) is not None and amcl_fresh:
            c = a.pose.covariance
            v.localization_score = localization_score(c[0], c[7], c[35])
        else:
            v.localization_score = 0.0
        if (raw := m.get("odom")) is not None:  # raw wheel odometry (calibration wizards)
            q = raw.pose.pose.orientation
            v.odom_pose = (raw.pose.pose.position.x, raw.pose.pose.position.y, quaternion_yaw(q.x, q.y, q.z, q.w))
            tw = raw.twist.twist
            v.odom_velocity = (tw.linear.x, tw.linear.y, tw.angular.z)
        if (imu := m.get("imu")) is not None:
            v.gyro_z_rad_s = float(imu.angular_velocity.z)
        odom = m.get("odom_f") or m.get("odom")
        if odom is not None:
            t = odom.twist.twist
            v.velocity = (t.linear.x, t.linear.y, t.angular.z)
        if (st := m.get("steer")) is not None:
            v.steering_rad = (float(st.angle_rad[0]), float(st.angle_rad[1]))
        if (plan := m.get("plan")) is not None:
            v.path = [(ps.pose.position.x, ps.pose.position.y,
                       quaternion_yaw(ps.pose.orientation.x, ps.pose.orientation.y, ps.pose.orientation.z,
                                      ps.pose.orientation.w)) for ps in plan.poses]
        v.vision_age_s = self._age("vision", now)
        if (vh := m.get("vision")) is not None:
            for chk in vh.checks:
                if chk.name.startswith("camera_"):
                    v.camera_ok[chk.name[7:]] = chk.level == 0 and v.vision_age_s <= 3.0
                elif chk.name.startswith("detector_"):
                    v.detector_backend[chk.name[9:]] = chk.message.split(":", 1)[0]
        if (bat := m.get("battery")) is not None:
            v.battery_pct = float(bat.percentage) * 100.0 if math.isfinite(bat.percentage) else 0.0
            v.battery_v, v.battery_a = float(bat.voltage), float(bat.current)
            v.charging = bat.current > CHARGING_CURRENT_A

    def _detections(self, now: float) -> dict[str, DetectionsMsg]:
        """Latest Detection2DArray per camera (new since the last call) as fleet API DetectionsMsg."""
        out: dict[str, DetectionsMsg] = {}
        for camera in self.cli_stream:
            key = f"det_{camera}"
            msg, t = self._msgs.get(key), self._last.get(key, 0.0)
            if msg is None or self._det_sent.get(camera) == t:
                continue
            self._det_sent[camera] = t
            out[camera] = detections_to_msg(self.agv_id, now, camera, int(self.p["camera_width"]),
                                            int(self.p["camera_height"]), msg)
        return out

    def _scan_base(self) -> list[tuple[float, float]] | None:
        """Latest LiDAR returns as (bearing, range) in the base frame, for detection-rule ranges (every 2nd beam)."""
        scan = self._msgs.get("scan")
        if scan is None:
            return None
        yaw = self._laser_mount_yaw()
        return [(scan.angle_min + i * scan.angle_increment + yaw, float(r))
                for i, r in enumerate(scan.ranges) if i % 2 == 0 and math.isfinite(r) and scan.range_min <= r]

    def scan_points(self) -> list[tuple[float, float]]:
        """Latest LiDAR returns as (x, y) in base_link through the full mounting transform (calibration)."""
        scan = self._msgs.get("scan")
        if scan is None:
            return []
        try:
            tf = self.tf_buffer.lookup_transform("base_link", self.p["laser_frame"], Time())
        except TransformException:
            return []
        q, t = tf.transform.rotation, tf.transform.translation
        yaw = quaternion_yaw(q.x, q.y, q.z, q.w)
        c, s = math.cos(yaw), math.sin(yaw)
        out: list[tuple[float, float]] = []
        for i, r in enumerate(scan.ranges):
            if math.isfinite(r) and scan.range_min <= r <= scan.range_max:
                a = scan.angle_min + i * scan.angle_increment
                lx, ly = r * math.cos(a), r * math.sin(a)
                out.append((t.x + c * lx - s * ly, t.y + s * lx + c * ly))
        return out

    def _laser_mount_yaw(self) -> float:
        if self._laser_yaw is None:
            try:
                tf = self.tf_buffer.lookup_transform("base_link", self.p["laser_frame"], Time())
                q = tf.transform.rotation
                self._laser_yaw = quaternion_yaw(q.x, q.y, q.z, q.w)
            except TransformException:
                return math.pi  # RPLIDAR default mounting until TF is available
        return self._laser_yaw

    # ---- traffic between AGVs ------------------------------------------------------------------
    def _traffic_in(self, fn: Any, msg: Any) -> None:
        pt = self.core.peer_traffic
        if pt is None or int(msg.agv_id) == self.agv_id:
            return
        with self.lock:
            fn(pt, msg, time.time())

    def _on_peer(self, m: Any) -> None:
        self._traffic_in(lambda pt, msg, now: pt.on_peer_state(peer_from_ros(msg), now), m)

    def _on_lock_req(self, m: Any) -> None:
        self._traffic_in(lambda pt, msg, now: pt.on_request(LockRequest(
            int(msg.agv_id), msg.zone_id, bool(msg.loaded), int(msg.request_seq), float(msg.lease_s),
            _stamp_s(msg.stamp)), now), m)

    def _on_lock_grant(self, m: Any) -> None:
        self._traffic_in(lambda pt, msg, now: pt.on_grant(LockGrant(
            int(msg.agv_id), msg.zone_id, int(msg.request_seq), _stamp_s(msg.stamp)), now), m)

    def _on_lock_rel(self, m: Any) -> None:
        self._traffic_in(lambda pt, msg, now: pt.on_release(LockRelease(
            int(msg.agv_id), msg.zone_id, int(msg.request_seq), _stamp_s(msg.stamp)), now), m)

    def _publish_traffic(self, msgs: list[Outgoing]) -> None:
        for out in msgs:
            if isinstance(out, PeerState):
                self.pub_peer.publish(peer_to_ros(out))
            elif isinstance(out, LockRequest):
                rq = ZoneLockRequest()
                _to_time(rq.stamp, out.stamp)
                rq.agv_id, rq.zone_id, rq.loaded = out.agv_id, out.zone_id, out.loaded
                rq.request_seq, rq.lease_s = out.request_seq, out.lease_s
                self.pub_lock_req.publish(rq)
            elif isinstance(out, LockGrant):
                g = ZoneLockGrant()
                _to_time(g.stamp, out.stamp)
                _to_time(g.lease_expires, out.stamp + self.core.peer_traffic.p.lock_lease_s
                         if self.core.peer_traffic else out.stamp)
                g.agv_id, g.zone_id, g.request_seq = out.agv_id, out.zone_id, out.request_seq
                self.pub_lock_grant.publish(g)
            else:
                r = ZoneLockRelease()
                _to_time(r.stamp, out.stamp)
                r.agv_id, r.zone_id, r.request_seq = out.agv_id, out.zone_id, out.request_seq
                self.pub_lock_rel.publish(r)

    # ---- loop ----------------------------------------------------------------------------------
    def _tick(self) -> None:
        now_mono, now = time.monotonic(), time.time()
        self.nav.poll(now_mono)
        self._poll_bt_state(now_mono)
        self._refresh_view(now_mono)
        scan_msg = sonar_msg = None
        if (scan := self._msgs.get("scan")) is not None and self._last["scan"] != self._scan_seen:
            self._scan_seen = self._last["scan"]
            try:
                scan_msg = scan_to_msg(self.agv_id, now, scan.ranges, scan.angle_min, scan.angle_increment,
                                       scan.range_min, scan.range_max, self._laser_mount_yaw(), self.view.pose)
            except ValueError:
                scan_msg = None
        if (sonar := self._msgs.get("sonar")) is not None:
            sonar_msg = sonar_to_msg(self.agv_id, now, list(sonar.range_m), self.p["sonar_max_range_m"])
        if now_mono >= self._next_sample:
            self._next_sample = now_mono + 1.0
            self._sample = self.monitor.sample()
            link = self.link_monitor.sample().info
        else:
            link = None
        with self.lock:
            if link is not None:
                self.core.set_link(link)
            dets = self._detections(now)
            if any(d.class_name == "person" for dm in dets.values() for d in dm.detections):
                self._person_t = now_mono
            self.view.person_age_s = now_mono - self._person_t
            self.core.set_perception(dets, self._scan_base(), now)
            dets = {c: self.core.rules.annotate(m) for c, m in dets.items()}  # ranges for the PC overlay
            self.core.tick(now, self.view, self._sample)
            self.bridge.publish(scan_msg, sonar_msg, self._sample, dets, self._take_live_map())
            state = self.core.state
            traffic = self.core.traffic_out()
        self._publish_traffic(traffic)
        self._publish_ros_status(state)
        self._publish_initial_pose(now_mono)
        self._save_pose(now_mono)

    def _publish_ros_status(self, state: AgvState) -> None:
        msg = AgvStatusMsg()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.agv_id = self.agv_id
        msg.state.value = STATE_CODES[state.value]
        v = self.view
        msg.pose.x, msg.pose.y, msg.pose.theta = v.pose
        msg.velocity.linear.x, msg.velocity.linear.y, msg.velocity.angular.z = v.velocity
        msg.battery_pct, msg.battery_voltage_v, msg.battery_current_a = v.battery_pct, v.battery_v, v.battery_a
        msg.charging = v.charging
        msg.motion_enabled = v.contactor_closed
        msg.estop_latched = self.core.estop_latched
        self.pub_status.publish(msg)

    def destroy_node(self) -> None:
        pt = self.core.peer_traffic
        if pt is not None:
            with self.lock:
                final = pt.offline_state(time.time())
            if final is not None:  # not while standing in a held zone (peers must keep it blocked)
                self.pub_peer.publish(peer_to_ros(final))
        self._live_pool.shutdown(wait=False, cancel_futures=True)
        self.bridge.stop()
        self.nav.stop()
        super().destroy_node()


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = AgentNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
