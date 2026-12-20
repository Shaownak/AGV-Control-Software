"""AGV agent core: state machine, fleet API command handling, alarms, status/health assembly. No ROS, no Zenoh.

Command semantics follow sim/fake_agv (the backend and UI are developed against it) with these robot-side rules
(CLAUDE.md hard safety rules):
- Soft E-stop latches (rule 4): motion disabled, navigation cancelled, manual control dropped. Only RELEASE_ESTOP
  (engineer) unlatches it, and motion stays disabled until ENABLE_MOTION. It is accepted in every state.
- Hardware stop conditions come from the Mega (contactor, E-stop inputs, bumpers, sonar stop, heartbeat watchdog):
  the agent mirrors them as ESTOP / FAULT and cancels navigation, but never re-enables motion by itself.
- Manual control needs the control lock (one session); teleop is accepted only from the holder in MANUAL, clamped
  to the manual limit, and replaced by zero when no teleop arrived for the dead-man timeout (rule 5).
- Every command and state change becomes an event (the PC writes them to the audit log, rule 8).
- Missions and goto_node run in agv_route (MissionRunner, behaviour trees) along the route graph's lanes, with zone
  locks through the traffic port (rule 7: no zone is entered before it is held). Pause, an E-stop or a fault halt
  the run; only an operator's resume continues it (rule 4: never auto-resume).
- Detection rules (detection_rules.py, configured from the PC): camera detections + LiDAR ranges -> slow (lower
  speed limit), stop (hold: route waits, free goals are cancelled and re-sent once clear, teleop zeroed) or alarm.
  They only add restrictions.
- Tunable parameters (fleet_api.params, P3.6): a published parameter set is stored and its live values are applied
  at once (base driver parameters, camera intrinsics for the rule bearings); the rest applies at the next start.
- Calibration wizards (calibration.py) run inside manual control, only for the control holder; wizard motion uses
  the teleop path (manual limit, timeouts, rules) and stops when the UI's polls stop or control ends.
- Journal (P4.2, fleet_api.journal): every event, every log record >= `journal_min_level` and a track sample (pose,
  state, speed, battery, mission) go to a durable journal on the AGV, also with no PC; the PC uploads what it missed
  through the fleet bridge's journal queryable (log upload and sync after reconnect, replay).
- Traffic between AGVs (agv_traffic, traffic_mode peer): peer broadcast, decentralised zone locks with quorum over
  the site roster, following and overtaking. The node carries its messages on /fleet/peers and /fleet/locks/*.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from agv_route.battery import BatteryParams, wants_auto_charge
from agv_route.bt import dock_claim, release_clear_zones
from agv_route.context import Board, Context, NavStatus, RobotSnapshot
from agv_route.params import RouteParams
from agv_route.planner import RoutePlanner
from agv_route.runner import MissionRunner
from agv_route.traffic import SoloTraffic, TrafficPort
from agv_traffic.messages import Outgoing
from agv_traffic.motion import SelfState
from agv_traffic.traffic import PeerTraffic
from fleet_api.faults import decode_fault_bits, lookup
from fleet_api.formats import (
    DETECTION_RULES_DOC_ID,
    ROSTER_DOC_ID,
    DetectionRules,
    MissionProgram,
    MissionStep,
    Roster,
    RouteGraph,
    StepType,
)
from fleet_api.journal import Journal, TrackRecorder
from fleet_api.limits import SafetyLimits, clamp_velocity
from fleet_api.maps import MapDoc
from fleet_api.models import (
    COMMAND_MIN_ROLE,
    AgvInfo,
    AgvState,
    AgvStatus,
    AlarmMsg,
    AutoMap,
    Battery,
    CommandName,
    CommandReply,
    CommandRequest,
    ConfigKind,
    ConfigOp,
    ConfigReply,
    ConfigRequest,
    Envelope,
    EventMsg,
    HealthCheck,
    HealthLevel,
    HealthReport,
    JournalEvent,
    LinkInfo,
    LinkType,
    LogLevel,
    LogRecord,
    MissionProgress,
    MissionRunState,
    PathMsg,
    Pose2D,
    Role,
    Severity,
    TeleopMsg,
    TrackSample,
    Velocity2D,
    VideoAction,
    VideoReply,
    VideoRequest,
)
from fleet_api.params import (
    CAMERAS,
    SPECS,
    TUNING_DOC_ID,
    ParamSet,
    ParamTarget,
    camera_intrinsics,
    changed,
    defaults,
    hfov_rad,
    ros_overrides,
)

from .calibration import CalibParams, CalibrationError, Session
from .config_store import ConfigStore, identity, parse_document
from .detection_rules import CameraGeometry, Effect, RulesEngine
from .explore import Explorer
from .frontier import ExploreParams
from .robot import NavResult, RobotPort, RobotView
from .system_health import SystemSample

# Mega faults that open the contactor (docs/serial_protocol.md section 3-4).
STOPPING_CODES = frozenset({"ESTOP-A", "ESTOP-B", "BUMPER", "SONAR-STOP", "HEARTBEAT-LOST", "HOMING-FAILED",
                            "BATTERY-CRITICAL"})
ESTOP_CODES = frozenset({"ESTOP-A", "ESTOP-B"})
MOTION_TASK_STATES = (AgvState.IDLE, AgvState.PAUSED, AgvState.RUNNING_MISSION)
RUN_STATES = (AgvState.RUNNING_MISSION, AgvState.CHARGING)  # a mission run is being executed
LOG_LEVELS = tuple(lv.value for lv in LogLevel)  # ascending severity
ROUTE_ALARMS = frozenset({"MISSION-SIGNAL-TIMEOUT", "TRAFFIC-BLOCKED", "CHARGE-FAILED"})
STICKY_ALARMS = frozenset({"NAV-GOAL-FAILED", "DOCK-FAILED"})  # stay until the next goal or clear_faults
QUIET_COMMANDS = (CommandName.PING, CommandName.SIGNAL)  # commands that do not count as someone at the AGV
QUIET_CALIBRATION = frozenset({"status"})  # calibrate actions that are polls: no event, no activity
MAX_PATH_POSES = 200


@dataclass(frozen=True)
class AgentParams:
    name: str = ""
    sw_version: str = "0.1.0"
    simulated: bool = False
    boot_timeout_s: float = 90.0  # base driver + Nav2 must be up by then, else FAULT
    base_timeout_s: float = 1.0  # base_status older than this = base driver / Mega link lost
    scan_timeout_s: float = 1.0  # LiDAR silent this long while not booting = LIDAR-FAIL (stops navigation)
    lidar_fitted: bool = True  # False on a test bot without LiDAR (docs/testbot.md): no scan expected
    autonomy: bool = True  # False on the test bot: no Nav2, goals and missions are refused, manual drive only
    scan_odometry: bool = False  # movement is measured by matching LiDAR scans: no autonomous driving without a match
    scan_odometry_lost_s: float = 2.0  # scans not matching for this long end autonomous driving
    explore: ExploreParams = field(default_factory=ExploreParams)  # auto mapping
    explore_watch_s: float = 5.0  # auto mapping stops when no PC app has been connected for this long
    cpu_hot_c: float = 80.0
    disk_full_pct: float = 90.0
    battery_low_pct: float = 20.0
    network_weak_dbm: float = -75.0  # Wi-Fi signal below this while Wi-Fi carries traffic -> NETWORK-WEAK
    log_buffer: int = 5000
    capabilities: tuple[str, ...] = ("swerve", "teleop", "slam", "nav2", "collision_monitor", "sonar", "vision")
    cameras: tuple[str, ...] = ("front", "rear")
    expect_hailo: bool = False  # True on a real AGV with the AI HAT+: any other detector raises HAILO-FAIL
    video_host: str = ""  # host in the WHEP URL; "" = the AGV's current IP (LinkInfo.ip)
    video_port: int = 8889
    video_keepalive_s: float = 15.0  # stream stops this long after the last start/keepalive (docs/fleet_api.md)
    vision_timeout_s: float = 3.0
    traffic_mode: str = "peer"  # peer = zone locks with the other AGVs (agv_traffic); solo = the only AGV on site
    roster: tuple[int, ...] = ()  # site roster used until the PC has published one (simulation); () = none
    route: RouteParams = field(default_factory=RouteParams)
    battery: BatteryParams = field(default_factory=BatteryParams)
    camera_hfov_rad: float = math.radians(60.0)  # TODO(hardware): C260 horizontal field of view
    camera_x_m: float = 0.30  # cameras sit at the chassis ends (front faces +x, rear -x)
    calib: CalibParams = field(default_factory=CalibParams)
    control_pc_timeout_s: float = 10.0  # manual control ends when the PC instance that granted it is silent this long
    journal_track_moving_s: float = 1.0  # track sample period while moving (journal, replay)
    journal_track_idle_s: float = 10.0  # track sample period while standing (and at every state change)
    journal_min_level: str = "info"  # log records at or above this level are journaled (debug|info|warning|error)

    def __post_init__(self) -> None:
        if self.traffic_mode not in ("peer", "solo"):
            raise ValueError("traffic_mode must be peer or solo")
        if self.journal_min_level not in LOG_LEVELS:
            raise ValueError(f"journal_min_level must be one of {', '.join(LOG_LEVELS)}")
        if not 0 < self.journal_track_moving_s <= self.journal_track_idle_s:
            raise ValueError("need 0 < journal_track_moving_s <= journal_track_idle_s")
        for name in ("boot_timeout_s", "base_timeout_s", "scan_timeout_s", "control_pc_timeout_s",
                     "scan_odometry_lost_s", "explore_watch_s"):
            if not getattr(self, name) > 0:
                raise ValueError(f"{name} must be > 0")
        if self.log_buffer < 100:
            raise ValueError("log_buffer must be >= 100")


@dataclass
class _Goal:
    x: float
    y: float
    theta: float
    label: str


@dataclass
class AgentCore:
    agv_id: int
    robot: RobotPort
    store: ConfigStore
    now: float
    params: AgentParams = field(default_factory=AgentParams)
    limits: SafetyLimits = field(default_factory=SafetyLimits)
    journal: Journal | None = None  # durable events / logs / track for the PC (None = not recorded, tests)

    def __post_init__(self) -> None:
        self.name = self.params.name or f"AGV-{self.agv_id:02d}"
        self.state = AgvState.BOOTING
        self.state_since = self.now
        self.boot_time = self.now
        self.estop_latched = False
        self.speed_limit = self.limits.max_speed_m_s
        self.loaded = False
        self.signals: set[str] = set()
        self.control_session = ""
        self.control_pc = ""  # PC (backend instance) heard last when control was granted; "" = none heard
        self.pc_heard: dict[str, float] = {}  # backend instance id -> last PC heartbeat (local time)
        self.teleop_target = (0.0, 0.0, 0.0)
        self.last_teleop = -math.inf
        self.goal: _Goal | None = None
        self.mapping = False
        self.explorer = Explorer(self.params.explore)
        self._watched_t = -math.inf  # last PC heartbeat with an open app
        self._scan_odom_good_t = self.now
        self.view = RobotView()
        self.alarms: dict[str, AlarmMsg] = {}
        self._agent_alarms: set[str] = set()
        self.outbox: deque[Envelope] = deque()
        self.logs: deque[LogRecord] = deque(maxlen=self.params.log_buffer)
        self.link = LinkInfo()
        self.video_requests: dict[str, float] = {}  # camera -> last start/keepalive
        self.graph: RouteGraph | None = None
        self.missions: dict[str, MissionProgram] = {}
        self.peer_traffic: PeerTraffic | None = (PeerTraffic(self.agv_id) if self.params.traffic_mode == "peer"
                                                 else None)
        self.traffic: TrafficPort = self.peer_traffic if self.peer_traffic is not None else SoloTraffic()
        self.roster: Roster | None = (Roster(roster_version=1, agv_ids=list(self.params.roster))
                                      if self.params.roster else None)
        self._traffic_alarms: set[str] = set()
        self.docked = ""  # charger / dock node the AGV stands docked at (its claim is kept while docked)
        hfov, cam_x = self.params.camera_hfov_rad, self.params.camera_x_m
        self.rules = RulesEngine(cameras={c: CameraGeometry(math.pi if c == "rear" else 0.0, hfov, cam_x)
                                          for c in self.params.cameras})
        self.rule_effect = Effect()
        self._goal_held = False  # a free goal cancelled by a stop rule (re-sent once clear)
        self._rule_cap_sent: float | None = None
        self._activity_t = self.now  # last state change / operator command (auto-charge waits for quiet)
        self.runner: MissionRunner | None = None
        self.pending_graph: RouteGraph | None = None  # activated while a mission ran: applied when it is not
        self._planner: RoutePlanner | None = None
        self._idle_board = Board()
        self._route_alarms: set[str] = set()
        self.tuning: ParamSet | None = None  # active tunable parameters (None = catalog defaults)
        self.calib: Session | None = None  # calibration wizard (inside manual control)
        self._calib_moving = False
        self._track = TrackRecorder(self.params.journal_track_moving_s, self.params.journal_track_idle_s)
        self._journal_min = LOG_LEVELS.index(self.params.journal_min_level)
        self._journal_failed = False
        self._load_stored()
        self._apply_cameras()
        self._log(LogLevel.INFO, "agent", f"{self.name} booting")

    # ------------------------------------------------------------------ helpers
    def _log(self, level: LogLevel, source: str, message: str) -> None:
        rec = LogRecord(stamp=self.now, level=level, source=source, message=message)
        self.logs.append(rec)
        if self.journal is not None and LOG_LEVELS.index(level.value) >= self._journal_min:
            self._journal(lambda j: j.append(self.now, log=rec))

    def _journal(self, write: Callable[[Journal], int]) -> None:
        """Journal writes never stop the agent (a full or failing disk only loses records)."""
        if self.journal is None:
            return
        try:
            write(self.journal)
        except (OSError, ValueError) as err:
            if not self._journal_failed:
                self._journal_failed = True
                self.logs.append(LogRecord(stamp=self.now, level=LogLevel.ERROR, source="journal",
                                           message=f"journal write failed: {err}"))

    def _event(self, kind: str, message: str, user: str = "", **data: Any) -> None:
        self.outbox.append(EventMsg(agv_id=self.agv_id, stamp=self.now, kind=kind, message=message, user=user,
                                    data=data))
        self._journal(lambda j: j.append(self.now, event=JournalEvent(kind=kind, message=message, user=user,
                                                                       data=data)))
        self._log(LogLevel.INFO, "agent", f"{kind}: {message}" + (f" (by {user})" if user else ""))

    def _set_state(self, state: AgvState, reason: str, user: str = "") -> None:
        if state is self.state:
            return
        old, self.state, self.state_since = self.state, state, self.now
        self._activity_t = self.now
        self._event("state", f"{old.value} -> {state.value}: {reason}", user, old=old.value, new=state.value)

    def _raise_alarm(self, code: str) -> None:
        if code in self.alarms:
            return
        info = lookup(code)
        msg = AlarmMsg(agv_id=self.agv_id, stamp=self.now, code=code,
                       severity=info.severity if info else Severity.ERROR,
                       message=info.title if info else f"Unknown fault {code}",
                       suggested_fix=info.fix_text if info else "")
        self.alarms[code] = msg
        self.outbox.append(msg)
        level = LogLevel.WARNING if msg.severity in (Severity.INFO, Severity.WARNING) else LogLevel.ERROR
        self._log(level, "alarm", f"{code}: {msg.message}")

    def _clear_alarm(self, code: str) -> None:
        msg = self.alarms.pop(code, None)
        if msg is not None:
            self.outbox.append(msg.model_copy(update={"active": False, "stamp": self.now}))
            self._log(LogLevel.INFO, "alarm", f"{code} cleared")

    def _load_stored(self) -> None:
        gid = self.store.active_id(ConfigKind.ROUTE_GRAPH)
        if gid and (doc := self.store.get(ConfigKind.ROUTE_GRAPH, gid)) and isinstance(doc.body, dict):
            self.graph = RouteGraph.model_validate(doc.body)
        for d in self.store.all(ConfigKind.MISSION):
            if isinstance(d.body, dict):
                p = MissionProgram.model_validate(d.body)
                self.missions[p.mission_id] = p
        ddoc = self.store.get(ConfigKind.DETECTION_RULES, DETECTION_RULES_DOC_ID)
        if ddoc is not None and isinstance(ddoc.body, dict) and hasattr(self, "rules"):
            self.rules.set_rules(DetectionRules.model_validate(ddoc.body).rules)
        tdoc = self.store.get(ConfigKind.PARAMS, TUNING_DOC_ID)
        if tdoc is not None and isinstance(tdoc.body, dict):
            self.tuning = ParamSet.model_validate(tdoc.body)  # the launch file already passed it to the nodes
        rdoc = self.store.get(ConfigKind.ROSTER, ROSTER_DOC_ID)
        if rdoc is not None and isinstance(rdoc.body, dict):
            self.roster = Roster.model_validate(rdoc.body)  # the PC's roster wins over the parameter
        for err in self.store.load_errors:
            self._log(LogLevel.ERROR, "config", f"could not load {err}")

    def startup_map(self) -> MapDoc | None:
        """The active map stored on the AGV (used to start localization at boot, PC not needed)."""
        mid = self.store.active_id(ConfigKind.MAP)
        doc = self.store.get(ConfigKind.MAP, mid) if mid else None
        if doc is None or not isinstance(doc.body, dict):
            return None
        return MapDoc.model_validate(doc.body)

    # ------------------------------------------------------------------ hardware conditions
    def _fault_codes(self, view: RobotView) -> set[str]:
        codes = set(decode_fault_bits(view.fault_bits))
        if self.state is AgvState.BOOTING:
            codes.discard("CONFIG-INVALID")  # expected until the base driver has sent the config
        return codes

    def _hardware_stop(self, view: RobotView) -> tuple[AgvState, str] | None:
        """A condition that stops the robot right now, or None. ESTOP wins over FAULT."""
        if view.base_age_s > self.params.base_timeout_s:
            return AgvState.FAULT, "base driver not responding"
        codes = self._fault_codes(view)
        if view.estop_inputs or codes & ESTOP_CODES:
            return AgvState.ESTOP, "hardware E-stop"
        if not view.base_link_ready:
            return AgvState.FAULT, f"Mega link down {view.base_link_fault}".strip()
        stopping = sorted(codes & STOPPING_CODES)
        if stopping:
            return AgvState.FAULT, "Mega fault " + ", ".join(stopping)
        if "CONFIG-INVALID" in codes:
            return AgvState.FAULT, "Mega configuration invalid"
        if any(view.motor_faults):
            return AgvState.FAULT, "hub motor fault"
        if self.params.lidar_fitted and view.scan_age_s > self.params.scan_timeout_s:
            return AgvState.FAULT, "LiDAR silent"
        return None

    def _sync_alarms(self, view: RobotView, sample: SystemSample | None) -> None:
        agent: set[str] = set()
        if self.estop_latched:
            agent.add("ESTOP-SOFT")
        if self.state is not AgvState.BOOTING:
            if view.base_age_s > self.params.base_timeout_s or not view.base_link_ready:
                agent.add("ARDUINO-LINK")
            if any(view.motor_faults):
                agent.add("MOTOR-FAULT")
            if self.params.lidar_fitted and view.scan_age_s > self.params.scan_timeout_s:
                agent.add("LIDAR-FAIL")
            if view.nav_expected and view.nav_ready and not view.pose_ok and not self.mapping:
                agent.add("LOCALIZATION-LOST")
        agent |= self._agent_alarms & STICKY_ALARMS  # stay until the next goal or clear_faults
        agent |= self._route_alarms | self._traffic_alarms | set(self.rule_effect.alarms)
        if sample is not None:
            if sample.cpu_temp_c >= self.params.cpu_hot_c:
                agent.add("CPU-HOT")
            if sample.disk_pct >= self.params.disk_full_pct:
                agent.add("DISK-FULL")
        if self.state is not AgvState.BOOTING and self.params.cameras:
            if view.vision_age_s > self.params.vision_timeout_s or not all(
                    view.camera_ok.get(c, False) for c in self.params.cameras):
                agent.add("CAMERA-FAIL")
            elif self.params.expect_hailo and any(b != "hailo" for b in view.detector_backend.values()):
                agent.add("HAILO-FAIL")
        if (self.link.type is LinkType.WIFI and self.link.rssi_dbm is not None
                and self.link.rssi_dbm < self.params.network_weak_dbm):
            agent.add("NETWORK-WEAK")
        if 0 < view.battery_pct < self.params.battery_low_pct and "BATTERY-LOW" not in self._fault_codes(view):
            agent.add("BATTERY-LOW")
        self._agent_alarms = agent
        wanted = agent | (self._fault_codes(view) if view.base_age_s <= self.params.base_timeout_s else set())
        for code in sorted(wanted - set(self.alarms)):
            self._raise_alarm(code)
        for code in sorted(set(self.alarms) - wanted):
            self._clear_alarm(code)

    def _stop_motion_tasks(self, reason: str) -> None:
        self._end_explore(reason, idle=False)
        if self.view.nav_result is NavResult.ACTIVE or self.goal is not None:
            self.robot.cancel_navigation()
        self._drop_control(reason)

    # ------------------------------------------------------------------ tuning and calibration
    def tuning_values(self) -> dict[str, float]:
        return self.tuning.resolved() if self.tuning else defaults()

    def _apply_cameras(self) -> None:
        """Camera field of view for the rule bearings from the calibrated focal lengths."""
        if self.tuning is None:
            return  # keep the agent parameter (camera_hfov_rad) until intrinsics are calibrated
        values = self.tuning.values
        for cam in CAMERAS:
            if cam in self.rules.cameras and f"camera.{cam}.fx" in values:
                geo = self.rules.cameras[cam]
                fov = hfov_rad(camera_intrinsics(values, cam)["fx"])
                self.rules.cameras[cam] = CameraGeometry(geo.yaw_rad, fov, geo.x_m)

    def _apply_tuning(self, ps: ParamSet, user: str) -> None:
        old = self.tuning.values if self.tuning else {}
        diff = changed(old, ps.values)
        self.tuning = ps
        live_base = {SPECS[n].ros_name for n in diff if SPECS[n].live and SPECS[n].target is ParamTarget.BASE}
        if live_base:
            base = ros_overrides(ps.values, ParamTarget.BASE)
            ok, msg = self.robot.apply_params({k: float(v) for k, v in base.items() if k in live_base})
            if not ok:
                self._log(LogLevel.WARNING, "params", f"live parameters not applied: {msg}")
        self._apply_cameras()
        live = [n for n in diff if SPECS[n].live]
        later = [n for n in diff if not SPECS[n].live]
        self._event("params", f"parameters v{ps.params_version}: {len(live)} applied now"
                    + (f", {len(later)} after restart ({', '.join(later)})" if later else ""), user,
                    version=ps.params_version, live=live, restart=later)

    def _camera_call(self, camera: str, op: str) -> tuple[bool, str]:
        return self.robot.camera_calibration(camera, op)

    def _calibrate(self, p: dict[str, Any], user: str) -> tuple[bool, str, dict[str, Any]]:
        action, session = str(p["action"]), str(p["session_id"])
        cal = self.calib
        if action == "status":
            if cal is None or cal.session_id != session:
                return True, "no calibration", {"calibration": None}
            cal.last_seen = self.now
            return True, cal.proc.phase, {"calibration": cal.status()}
        if self.state is not AgvState.MANUAL or not self.control_session or self.control_session != session:
            return False, "take manual control first (the wizard needs the control lock)", {}
        try:
            if action == "start":
                if cal is not None and cal.session_id == session and cal.proc.phase in ("running", "input"):
                    return False, f"{cal.proc.TITLE} is still running: cancel it first", {}
                inputs = {k: float(v) for k, v in dict(p.get("inputs") or {}).items()}
                self.calib = cal = Session.start(session, str(p["procedure"]), inputs, self.tuning_values(),
                                                 self.params.calib, self._camera_call, self.now)
                self._event("calibration", f"{cal.proc.TITLE} started", user, procedure=cal.proc.NAME)
            elif cal is None or cal.session_id != session:
                return False, "no calibration running", {}
            elif action == "next":
                cal.proc.next(self.now)
            elif action == "input":
                cal.proc.give({k: float(v) for k, v in dict(p.get("inputs") or {}).items()}, self.now)
            elif action == "cancel":
                self._end_calibration("cancelled by the user")
            else:
                return False, f"unknown action {action}", {}
        except CalibrationError as exc:
            return False, str(exc), {"calibration": cal.status() if cal else None}
        cal.last_seen = self.now
        if cal.proc.phase == "done":
            self._event("calibration", f"{cal.proc.TITLE} done: {cal.proc.message}", user,
                        procedure=cal.proc.NAME, proposal=cal.proc.proposal)
        return True, cal.proc.message, {"calibration": cal.status()}

    def _end_calibration(self, reason: str) -> None:
        cal = self.calib
        if cal is None or cal.finished:
            return
        cal.proc.phase, cal.proc.message = "cancelled", reason
        self._event("calibration", f"{cal.proc.TITLE} cancelled: {reason}", procedure=cal.proc.NAME)
        if self._calib_moving:
            self.robot.send_teleop(0.0, 0.0, 0.0)
            self._calib_moving = False

    def _tick_calibration(self, now: float) -> tuple[float, float, float] | None:
        """Wizard motion for this cycle, or None when the wizard is not driving (teleop applies)."""
        cal = self.calib
        if cal is None or cal.finished:
            self._calib_moving = False
            return None
        if now - cal.last_seen > self.params.calib.keepalive_timeout_s:
            self._end_calibration("the UI stopped polling (keepalive)")
            return (0.0, 0.0, 0.0)
        phase = cal.proc.phase
        cmd = cal.proc.update(self.view, self.robot.scan_points(), now)
        if cal.proc.phase == "done" and phase != "done":
            self._event("calibration", f"{cal.proc.TITLE} done: {cal.proc.message}", procedure=cal.proc.NAME,
                        proposal=cal.proc.proposal)
        elif cal.proc.phase == "failed" and phase != "failed":
            self._event("calibration", f"{cal.proc.TITLE} failed: {cal.proc.message}", procedure=cal.proc.NAME)
        if cal.proc.phase != "running" and not self._calib_moving:
            return None
        self._calib_moving = cal.proc.MOVES and cal.proc.phase == "running"
        if self._calib_moving and self.rule_effect.hold:
            cal.proc.message = "held by a detection stop rule: waiting until it clears"
        c = self.params.calib
        vmax = min(c.max_speed_m_s, self.limits.manual_max_speed_m_s, self.speed_limit)
        return clamp_velocity(cmd[0], cmd[1], cmd[2], vmax, min(c.max_yaw_rate_rad_s, self.limits.max_yaw_rate_rad_s))

    def _drop_control(self, reason: str) -> None:
        self._end_calibration(f"manual control ended ({reason})")
        if not self.control_session:
            return
        self.control_session = ""
        self.control_pc = ""
        self.teleop_target = (0.0, 0.0, 0.0)
        self.robot.send_teleop(0.0, 0.0, 0.0)
        if self.state is AgvState.MANUAL:
            self._set_state(AgvState.IDLE, f"manual control ended ({reason})")

    # ------------------------------------------------------------------ cycle
    def tick(self, now: float, view: RobotView, sample: SystemSample | None = None) -> None:
        """Called at the agent rate (20 Hz) with a fresh robot view."""
        self.now, self.view = now, view
        self._expire_video(now)
        self._traffic_self()
        hw = self._hardware_stop(view)
        self._sync_alarms(view, sample)

        if self.state is AgvState.BOOTING:
            nav_ok = view.nav_ready or not view.nav_expected
            base_up = view.base_age_s <= self.params.base_timeout_s and view.base_link_ready
            if hw is None and nav_ok:
                self._set_state(AgvState.IDLE if view.homed else AgvState.HOMING, "boot complete")
            elif hw is not None and base_up and nav_ok:
                # Booted with a stop condition, e.g. the HEARTBEAT-LOST the Mega latched while the Pi rebooted: show
                # it at once so it can be cleared (BOOTING refuses CLEAR_FAULTS). Motion stays disabled.
                self._set_state(hw[0], f"boot complete: {hw[1]}")
            elif now - self.boot_time > self.params.boot_timeout_s:
                missing = [n for n, ok in (("base driver", hw is None), ("navigation", nav_ok)) if not ok]
                reason = hw[1] if hw else "navigation not ready"
                self._set_state(AgvState.FAULT, f"boot timeout ({', '.join(missing)}): {reason}")
            self._traffic_tick()  # heard by the other AGVs while booting (their quorum counts us)
            return

        if hw is not None:
            state, reason = hw
            if self.estop_latched:
                state = AgvState.ESTOP
            if self.state is not state:
                if self.state is AgvState.RUNNING_MISSION and self.goal:
                    self._event("mission", f"goal {self.goal.label} interrupted: {reason}")
                self._pause_run(reason)
                self._stop_motion_tasks(reason)
                self._set_state(state, reason)
        elif self.estop_latched:
            self._set_state(AgvState.ESTOP, "soft E-stop latched")
        elif self.state in (AgvState.FAULT, AgvState.ESTOP):
            # Cause gone (latched Mega faults clear only after CLEAR_FAULTS). Motion stays disabled: the Mega
            # needs a new MOTION_ENABLE, which only ENABLE_MOTION sends (no auto-resume).
            self._set_state(AgvState.IDLE if view.homed else AgvState.HOMING, "fault cleared")

        if self.state is AgvState.HOMING and view.homed:
            self._set_state(AgvState.IDLE, "steering homed")
        elif self.state is AgvState.IDLE and not view.homed and hw is None:
            self._set_state(AgvState.HOMING, "steering not homed")

        self._tick_rules()
        self._tick_scan_odometry()
        self._tick_explore()
        self._tick_route()
        self._tick_battery()
        self._traffic_tick()
        self._journal_track()

        if self.state is AgvState.RUNNING_MISSION and self.goal is not None and not self._goal_held:
            if view.nav_result is NavResult.SUCCEEDED:
                self._event("mission", f"goal {self.goal.label if self.goal else ''} reached")
                self.goal = None
                self._set_state(AgvState.IDLE, "goal reached")
            elif view.nav_result in (NavResult.FAILED, NavResult.CANCELLED):
                label = self.goal.label if self.goal else ""
                self._event("mission", f"goal {label} {view.nav_result.value}: {view.nav_message}")
                if view.nav_result is NavResult.FAILED:
                    self._agent_alarms.add("NAV-GOAL-FAILED")
                    self._raise_alarm("NAV-GOAL-FAILED")
                self.goal = None
                self._set_state(AgvState.IDLE, f"goal {view.nav_result.value}")

        if self.control_session and self.control_pc:
            silent = now - self.pc_heard.get(self.control_pc, -math.inf)
            if silent > self.params.control_pc_timeout_s:
                # The PC that granted control is gone (killed, restarted, network): its control lock died with it.
                self._drop_control(f"PC silent for {silent:.0f} s")

        if self.state is AgvState.MANUAL:
            wizard = self._tick_calibration(now)
            if wizard is not None:
                self.robot.send_teleop(*self._rule_limited(wizard))
            else:
                if now - self.last_teleop > self.limits.deadman_timeout_s:
                    self.teleop_target = (0.0, 0.0, 0.0)  # dead-man (rule 5)
                self.robot.send_teleop(*self._rule_limited(self.teleop_target))
        elif self.calib is not None and not self.calib.finished:
            self._end_calibration(f"AGV left manual control ({self.state.value})")

    def _journal_track(self) -> None:
        v = self.view
        speed = math.hypot(v.velocity[0], v.velocity[1])
        if self.journal is None or not self._track.due(self.now, self.state, speed):
            return
        prog = self.mission_progress()
        sample = TrackSample(x=v.pose[0], y=v.pose[1], theta=v.pose[2], state=self.state, speed_m_s=speed,
                             battery_pct=v.battery_pct, map_id=self.store.active_id(ConfigKind.MAP),
                             mission_id=prog.mission_id, step=prog.step)
        self._journal(lambda j: j.append(self.now, track=sample))

    def on_pc_heartbeat(self, instance_id: str, now: float, apps: int | None = None) -> None:
        """A PC heartbeat (informational: nothing but manual control depends on the PC). Manual control is granted
        through one backend instance; once that instance is silent for `control_pc_timeout_s` the control lock is
        dropped (the dead-man has already stopped the AGV), so a restarted PC can take control again. Auto mapping
        also needs an open app (`apps`; None = the PC does not say)."""
        if apps is None or apps > 0:
            self._watched_t = now
        if instance_id not in self.pc_heard and self.pc_heard:
            self._event("link", "PC backend instance changed" if any(
                now - t <= self.params.control_pc_timeout_s for t in self.pc_heard.values()) else "PC heard again")
        elif not self.pc_heard:
            self._event("link", "PC heard")
        self.pc_heard[instance_id] = now
        for i in [i for i, t in self.pc_heard.items() if now - t > 10 * self.params.control_pc_timeout_s]:
            del self.pc_heard[i]

    def set_link(self, info: LinkInfo) -> None:
        """Active network link from the link monitor; a change of link type is a failover event."""
        if info.type is not self.link.type:
            old = self.link.type
            self._event("link", f"network link {old.value} -> {info.type.value}" + (f" ({info.ip})" if info.ip else ""),
                        old=old.value, new=info.type.value, ip=info.ip)
        self.link = info

    # ------------------------------------------------------------------ PC -> AGV
    def handle_command(self, req: CommandRequest, now: float) -> CommandReply:
        self.now = now
        required = COMMAND_MIN_ROLE[req.command]
        data: dict[str, Any] = {}
        if not req.role.allows(required):
            ok, msg = False, f"{req.command.value} needs role {required.value}"
        elif self.state is AgvState.BOOTING and req.command not in (CommandName.PING, CommandName.SOFT_ESTOP):
            ok, msg = False, "AGV is booting"
        else:
            try:
                ok, msg, data = self._dispatch(req)
            except (KeyError, TypeError, ValueError) as exc:
                ok, msg, data = False, f"bad parameters: {exc}", {}
        poll = req.command is CommandName.CALIBRATE and req.params.get("action") in QUIET_CALIBRATION
        if req.command not in QUIET_COMMANDS and not poll:
            self._activity_t = now
        if not poll:
            self._event("command", f"{req.command.value}: {'ok' if ok else 'rejected'} {msg}".strip(), req.user,
                        command=req.command.value, ok=ok, role=req.role.value)
        return CommandReply(agv_id=self.agv_id, stamp=now, request_id=req.request_id, ok=ok, message=msg,
                            state=self.state, data=data)

    def _dispatch(self, req: CommandRequest) -> tuple[bool, str, dict[str, Any]]:
        c, p, user = req.command, req.params, req.user
        v = self.view
        hw = self._hardware_stop(v) if self.state is not AgvState.BOOTING else None
        if c is CommandName.PING:
            return True, "pong", {"agv_stamp": self.now}
        if c is CommandName.SOFT_ESTOP:
            self.estop_latched = True
            self.robot.set_motion_enabled(False)
            self._pause_run("soft E-stop")
            self._stop_motion_tasks("soft E-stop")
            self.goal = None
            self._set_state(AgvState.ESTOP, "soft E-stop", user)
            self._agent_alarms.add("ESTOP-SOFT")
            self._raise_alarm("ESTOP-SOFT")
            return True, "soft E-stop latched", {}
        if c is CommandName.RELEASE_ESTOP:
            if not self.estop_latched and self.state is not AgvState.ESTOP:
                return False, "no E-stop latched", {}
            if v.estop_inputs:
                return False, "hardware E-stop still pressed", {}
            if self._fault_codes(v) & ESTOP_CODES:
                return False, "clear the hardware E-stop fault first (clear_faults)", {}
            self.estop_latched = False
            self._agent_alarms.discard("ESTOP-SOFT")
            self._clear_alarm("ESTOP-SOFT")
            self._set_state(AgvState.IDLE if v.homed else AgvState.HOMING, "E-stop released", user)
            return True, "released; motion stays disabled until enabled", {}
        if c is CommandName.CLEAR_FAULTS:
            self.robot.clear_faults()
            self._clear_sticky()
            pending = sorted(self._fault_codes(v) & STOPPING_CODES)
            if v.estop_inputs:
                return False, "hardware E-stop still pressed", {"active": pending}
            return True, "fault clear sent to the Mega" + (f" (was: {', '.join(pending)})" if pending else ""), \
                {"active": pending}
        if c is CommandName.ENABLE_MOTION:
            if self.state not in (*MOTION_TASK_STATES, AgvState.MANUAL, AgvState.CHARGING):
                return False, f"cannot enable motion in {self.state.value}", {}
            if self.estop_latched or hw is not None:
                return False, "E-stop or fault active", {}
            ok, msg = self.robot.set_motion_enabled(True)
            return ok, "motion enable requested" if ok else msg, {}
        if c is CommandName.DISABLE_MOTION:
            self.robot.set_motion_enabled(False)
            return True, "motion disabled", {}
        if c is CommandName.PAUSE and self._end_explore(f"paused by {user or 'operator'}"):
            return True, "auto mapping stopped", {}
        if c is CommandName.PAUSE:
            if self.state not in RUN_STATES:
                return False, f"nothing to pause in {self.state.value}", {}
            self._pause_run(f"paused by {user or 'operator'}")
            self.robot.cancel_navigation()
            self._set_state(AgvState.PAUSED, "paused", user)
            return True, "paused", {}
        if c is CommandName.RESUME:
            if self.state is AgvState.ESTOP or self.estop_latched:
                return False, "release the E-stop first", {}
            if self.state not in (AgvState.PAUSED, AgvState.IDLE):
                return False, f"nothing to resume in {self.state.value}", {}
            if self.runner is not None and self.runner.state is MissionRunState.PAUSED:
                if not v.nav_ready:
                    return False, "navigation is not running", {}
                self.runner.resume(self._route_ctx(self.runner.board))
                self._set_state(AgvState.RUNNING_MISSION, f"{self.runner.label} resumed", user)
                return True, "resumed", {}
            if self.goal is None:
                return False, f"nothing to resume in {self.state.value}", {}
            return self._start_goal(self.goal, user, "resumed")
        if c is CommandName.SET_SPEED_LIMIT:
            value = float(p["speed_limit_m_s"])
            if not math.isfinite(value) or value <= 0:
                return False, "speed limit must be > 0", {}
            self.speed_limit = min(value, self.limits.max_speed_m_s)
            self.robot.set_speed_limit(self.speed_limit)
            return True, f"speed limit {self.speed_limit:.2f} m/s", {"applied_m_s": self.speed_limit}
        if c in (CommandName.GOTO_POSE, CommandName.GOTO_NODE, CommandName.START_MISSION):
            if self.state not in MOTION_TASK_STATES:
                return False, f"cannot start motion tasks in {self.state.value}", {}
            if not self.params.autonomy:
                return False, "this robot has no autonomous driving (manual drive only)", {}
            if not v.nav_ready:
                return False, "navigation is not running", {}
            if c is CommandName.GOTO_POSE:
                if self.docked:
                    return False, f"docked at {self.docked}: undock with a goto_node first", {}
                goal = self._goal_from(c, p)
                if isinstance(goal, str):
                    return False, goal, {}
                self._end_explore("replaced by goto_pose")
                self._end_run("replaced by goto_pose")
                return self._start_goal(goal, user, c.value)
            return self._start_run(c, p, user)
        if c is CommandName.CANCEL_MISSION and self._end_explore(f"stopped by {user or 'operator'}"):
            return True, "auto mapping stopped; the map so far is kept until you save it", {}
        if c is CommandName.CANCEL_MISSION:
            running = self.runner is not None and not self.runner.finished
            if self.goal is None and not running and self.state not in (*RUN_STATES, AgvState.PAUSED):
                return False, "no mission running", {}
            self._end_run(f"cancelled by {user or 'operator'}")
            self.robot.cancel_navigation()
            self.goal = None
            if self.state in (*RUN_STATES, AgvState.PAUSED):
                self._set_state(AgvState.IDLE, "mission cancelled", user)
            return True, "cancelled", {}
        if c is CommandName.SIGNAL:
            self.signals.add(str(p["name"]))
            return True, "signal set", {}
        if c is CommandName.SET_LOADED:
            self.loaded = bool(p["loaded"])
            return True, f"loaded={self.loaded}", {}
        if c is CommandName.ACQUIRE_CONTROL:
            session = str(p["session_id"])
            if not session:
                return False, "session_id required", {}
            if self.control_session and self.control_session != session:
                return False, "control is held by another session", {}
            if self.state not in (AgvState.IDLE, AgvState.PAUSED, AgvState.MANUAL):
                return False, f"cannot take manual control in {self.state.value}", {}
            self.control_session = session
            heard = [(t, i) for i, t in self.pc_heard.items() if self.now - t <= self.params.control_pc_timeout_s]
            self.control_pc = max(heard)[1] if heard else ""
            self.teleop_target = (0.0, 0.0, 0.0)
            self._set_state(AgvState.MANUAL, "manual control", user)
            return True, "control acquired", {}
        if c is CommandName.RELEASE_CONTROL:
            if self.control_session != str(p["session_id"]):
                return False, "not the control holder", {}
            self._drop_control("released")
            return True, "control released", {}
        if c is CommandName.START_MAPPING and p.get("auto"):
            return self._start_explore(user)
        if c is CommandName.START_MAPPING:
            if self.mapping:
                return False, "mapping already running", {}
            if self.state not in (AgvState.IDLE, AgvState.MANUAL, AgvState.PAUSED):
                return False, f"cannot start mapping in {self.state.value}", {}
            ok, msg = self.robot.start_mapping()
            self.mapping = ok
            self.explorer = Explorer(self.params.explore)
            return ok, msg, {}
        if c is CommandName.STOP_MAPPING:
            return self._stop_mapping(p, user)
        if c is CommandName.HOME_STEERING:
            if self.state not in (AgvState.IDLE, AgvState.FAULT, AgvState.HOMING):
                return False, f"cannot home in {self.state.value}", {}
            ok, msg = self.robot.home_steering()
            if ok and hw is None:
                self._set_state(AgvState.HOMING, "homing requested", user)
            return ok, msg, {}
        if c is CommandName.SELF_TEST:
            report = self.health(None)
            errors = [ch.name for ch in report.checks if ch.level is HealthLevel.ERROR]
            msg = "self-test passed" if not errors else "self-test failed: " + ", ".join(errors)
            return not errors, msg, {"report": report.model_dump(mode="json")}
        if c is CommandName.REBOOT:
            ok, msg = self.robot.reboot()
            return ok, msg, {}
        if c is CommandName.CALIBRATE:
            return self._calibrate(p, user)
        return False, f"unsupported command {c.value}", {}

    def _goal_from(self, c: CommandName, p: dict[str, Any]) -> _Goal | str:
        if c is CommandName.GOTO_POSE:
            x, y = float(p["x"]), float(p["y"])
            theta = float(p.get("theta", self.view.pose[2]))
            if not all(math.isfinite(a) for a in (x, y, theta)):
                return "pose must be finite"
            return _Goal(x, y, theta, f"({x:.2f}, {y:.2f})")
        if self.graph is None:
            return "no route graph loaded"
        node_id = str(p["node_id"])
        node = next((n for n in self.graph.nodes if n.id == node_id), None)
        if node is None:
            return f"unknown node {node_id}"
        theta = node.heading if node.heading is not None else self.view.pose[2]
        return _Goal(node.x, node.y, theta, node_id)

    # ------------------------------------------------------------------ mission runs (agv_route)
    def planner(self) -> RoutePlanner | None:
        if self.graph is None:
            return None
        if self._planner is None or self._planner.graph is not self.graph:
            self._planner = RoutePlanner(self.graph, self.params.route)
        return self._planner

    def _route_ctx(self, board: Board) -> Context:
        planner = self.planner()
        assert planner is not None
        v = self.view
        return Context(
            now=self.now, robot=self.robot, traffic=self.traffic, planner=planner, params=self.params.route,
            board=board, max_speed_m_s=self._effective_limit(), signals=self.signals, hold=self.rule_effect.hold,
            state=RobotSnapshot(pose=v.pose, battery_pct=v.battery_pct, charging=v.charging,
                                nav=NavStatus(v.nav_result.value), nav_message=v.nav_message,
                                dock=NavStatus(v.dock_result.value), dock_message=v.dock_message),
            emit=lambda msg: self._event("mission", msg), set_loaded=self._set_loaded,
            docked=self.docked, set_docked=self._set_docked)

    # ------------------------------------------------------------------ detection rules (P3.5)
    def set_perception(self, detections: dict[str, Any], scan_base: list[tuple[float, float]] | None,
                       now: float) -> None:
        """Latest camera detections (DetectionsMsg per camera) and LiDAR returns (bearing, range) in the base frame."""
        self.rules.update(detections, scan_base, now)

    def _effective_limit(self) -> float:
        cap = self.rule_effect.speed_cap_m_s
        return self.speed_limit if cap is None else min(self.speed_limit, cap)

    def _rule_limited(self, v: tuple[float, float, float]) -> tuple[float, float, float]:
        if self.rule_effect.hold:
            return 0.0, 0.0, 0.0
        cap = self.rule_effect.speed_cap_m_s
        speed = math.hypot(v[0], v[1])
        if cap is None or speed <= cap or speed == 0.0:
            return v
        k = cap / speed
        return v[0] * k, v[1] * k, v[2]

    def _tick_rules(self) -> None:
        old = self.rule_effect
        eff = self.rules.evaluate(self.now)
        self.rule_effect = eff
        for name in sorted(set(eff.active) - set(old.active)):
            rule = next(r for r in self.rules.rules if r.name == name)
            what = f"slow to {rule.speed_m_s:.2f} m/s" if rule.speed_m_s is not None else rule.action.value
            self._event("detection", f"rule {name} active: {rule.class_name} within {rule.within_m:.1f} m "
                                     f"{rule.zone.value} -> {what}", rule=name, action=rule.action.value)
        for name in sorted(set(old.active) - set(eff.active)):
            self._event("detection", f"rule {name} cleared", rule=name)
        # Free goals (goto_pose) have no route: apply the limit and the hold here.
        free = self.goal is not None and self.state is AgvState.RUNNING_MISSION and self.runner is None
        if free:
            limit = self._effective_limit()
            if limit != self._rule_cap_sent:
                self.robot.set_speed_limit(limit)
                self._rule_cap_sent = limit
            if eff.hold and not self._goal_held:
                self.robot.cancel_navigation()
                self._goal_held = True
            elif not eff.hold and self._goal_held and self.goal is not None:
                self._goal_held = False
                self.robot.navigate_to(self.goal.x, self.goal.y, self.goal.theta)
        else:
            self._goal_held = False
            if self._rule_cap_sent is not None and self.runner is None:
                self.robot.set_speed_limit(self.speed_limit)
                self._rule_cap_sent = None

    def _set_docked(self, node_id: str) -> None:
        if node_id != self.docked:
            self.docked = node_id
            self._event("mission", f"docked at {node_id}" if node_id else "undocked")

    def _clear_sticky(self) -> None:
        for code in STICKY_ALARMS:
            self._agent_alarms.discard(code)
            self._clear_alarm(code)

    def _is_charger(self, node_id: str) -> bool:
        node = self.graph.node(node_id) if self.graph is not None else None
        return node is not None and node.type.value in ("charger", "dock")

    def _set_loaded(self, loaded: bool) -> None:
        if loaded != self.loaded:
            self.loaded = loaded
            self._event("mission", f"loaded={loaded}")

    def _start_run(self, c: CommandName, p: dict[str, Any], user: str) -> tuple[bool, str, dict[str, Any]]:
        if self.graph is None:
            return False, "no route graph loaded", {}
        bp = self.params.battery
        low = 0.0 < self.view.battery_pct < bp.min_start_pct
        if c is CommandName.GOTO_NODE:
            node_id = str(p["node_id"])
            if self.graph.node(node_id) is None:
                return False, f"unknown node {node_id}", {}
            if low and not self._is_charger(node_id):
                return False, f"battery {self.view.battery_pct:.0f}% < {bp.min_start_pct:.0f}%: only goals at a " \
                    "charger are accepted", {}
            program = MissionProgram(mission_id="goto", version=0, route_graph_id=self.graph.graph_id,
                                     steps=[MissionStep(type=StepType.GO_TO, target=node_id)])
            label = f"goto {node_id}"
        else:
            mid = str(p["mission_id"])
            if low:
                return False, f"battery {self.view.battery_pct:.0f}% < {bp.min_start_pct:.0f}%: charge first", {}
            found = self.missions.get(mid)
            if found is None:
                return False, f"unknown mission {mid}", {}
            check = found.validate_against(self.graph)
            if not check.ok:
                return False, f"mission {mid} does not fit route graph {self.graph.graph_id}: " + \
                    "; ".join(check.errors), {}
            program, label = found, mid
        self._end_explore(f"replaced by {label}")
        self._end_run(f"replaced by {label}")
        if self.goal is not None:
            self.robot.cancel_navigation()
            self.goal = None
        self.runner = MissionRunner(program, label)
        self._clear_sticky()
        self._set_state(AgvState.RUNNING_MISSION, f"{c.value} {label}", user)
        return True, f"{label} started", {"mission_id": label}

    def _pause_run(self, reason: str) -> None:
        if self.runner is not None and self.runner.active and self.graph is not None:
            self.runner.pause(self._route_ctx(self.runner.board), reason)
            self.robot.set_speed_limit(self.speed_limit)

    def _end_run(self, reason: str) -> None:
        if self.runner is not None and not self.runner.finished and self.graph is not None:
            self.runner.cancel(self._route_ctx(self.runner.board), reason)
            self.robot.set_speed_limit(self.speed_limit)
        self.runner = None
        self._route_alarms = set()

    def _tick_route(self) -> None:
        """Run the active mission (in RUNNING_MISSION / CHARGING) and release zones the AGV has left."""
        if self.graph is None:
            return
        runner = self.runner
        if runner is not None and runner.active and self.state in RUN_STATES:
            ctx = self._route_ctx(runner.board)
            runner.tick(ctx)
            self._route_alarms = ctx.alarms & ROUTE_ALARMS
            if runner.state is MissionRunState.DONE:
                self.robot.set_speed_limit(self.speed_limit)
                self._set_state(AgvState.IDLE, f"{runner.label} complete")
            elif runner.state is MissionRunState.FAILED:
                self.robot.set_speed_limit(self.speed_limit)
                code = runner.board.failure_alarm or "NAV-GOAL-FAILED"
                self._agent_alarms.add(code)
                self._raise_alarm(code)
                self._set_state(AgvState.IDLE, f"{runner.label} failed: {runner.message}")
            elif runner.charging:
                self._set_state(AgvState.CHARGING, f"charging ({runner.label})")
            else:
                self._set_state(AgvState.RUNNING_MISSION, f"{runner.label} running")
        if runner is None or not runner.active:
            self._route_alarms = set()
            if self.pending_graph is not None:
                self.graph, self.pending_graph = self.pending_graph, None
                self._event("config", f"route graph {self.graph.graph_id} v{self.graph.version} activated")
            release_clear_zones(self._route_ctx(self._idle_board), frozenset())

    # ------------------------------------------------------------------ traffic between AGVs (agv_traffic)
    def _traffic_self(self) -> None:
        pt = self.peer_traffic
        if pt is None:
            return
        pt.set_graph(self.graph)
        pt.set_roster(self.roster)
        v = self.view
        th = v.pose[2]
        bx, by, _ = v.velocity
        me = SelfState(self.agv_id, pose=v.pose, vx=bx * math.cos(th) - by * math.sin(th),
                       vy=bx * math.sin(th) + by * math.cos(th), state=self.state.value, loaded=self.loaded,
                       person_seen_t=self.now - v.person_age_s)
        r = self.runner
        route = r.board.route if r is not None and r.active else None
        if route is not None and route.legs and self.graph is not None:
            i = min(r.board.leg_index, len(route.legs) - 1) if r is not None else 0
            leg = route.legs[i]
            lane = next((ln for ln in self.graph.lanes if ln.id == leg.lane_id), None)
            if lane is not None:
                me.lane_id, me.lane_speed_m_s = lane.id, leg.speed_limit_m_s
                me.reverse = lane.to_node != leg.to_node
            me.next_lanes = [lg.lane_id for lg in route.legs[i + 1:] if lg.lane_id][:3]
        pt.update_self(me)

    def _traffic_tick(self) -> None:
        pt = self.peer_traffic
        if pt is None:
            return
        pt.tick(self.now)
        for e in pt.events:
            self._event("traffic", e)
        pt.events.clear()
        self._traffic_alarms = set(pt.alarms)

    def traffic_out(self) -> list[Outgoing]:
        """Peer messages for the node to publish (PeerState, zone lock request / grant / release)."""
        return self.peer_traffic.drain() if self.peer_traffic is not None else []

    # ------------------------------------------------------------------ battery (P3.4)
    def _tick_battery(self) -> None:
        """Keep the claim of the charger the AGV is docked at; forget it once the AGV was moved away by hand; start
        an automatic charging run when idle, quiet and low (agv_route.battery)."""
        v, rp = self.view, self.params.route
        running = self.runner is not None and self.runner.active
        node = self.graph.node(self.docked) if self.docked and self.graph is not None else None
        moved_away = node is None or math.hypot(node.x - v.pose[0], node.y - v.pose[1]) > 2 * rp.arrive_tolerance_m
        if self.docked and not running and moved_away:
            self.traffic.release(dock_claim(self.docked), self.now)
            self._set_docked("")  # moved away (manual control) or the graph changed
        if self.docked:
            self.traffic.request((dock_claim(self.docked),), self.now)  # keep the reservation alive
        if self.graph is None or running or self._agent_alarms & STICKY_ALARMS:
            return  # a failed run (e.g. DOCK-FAILED) waits for an operator (clear_faults) instead of retrying
        has_charger = any(n.type.value in ("charger", "dock") for n in self.graph.nodes)
        if wants_auto_charge(self.params.battery, now=self.now, idle=self.state is AgvState.IDLE,
                             motion_enabled=v.contactor_closed, battery_pct=v.battery_pct,
                             quiet_since=self._activity_t, docked_charging=bool(self.docked),
                             has_charger=has_charger) and v.nav_ready:
            pct = self.params.battery.auto_charge_resume_pct
            program = MissionProgram(mission_id="charge", version=0, route_graph_id=self.graph.graph_id,
                                     steps=[MissionStep(type=StepType.CHARGE_UNTIL_PCT, value=pct)])
            self.runner = MissionRunner(program, "auto-charge")
            self._clear_sticky()
            self._event("mission", f"battery {v.battery_pct:.0f}% < {self.params.battery.auto_charge_below_pct:.0f}%:"
                                   f" charging at the nearest free charger up to {pct:.0f}% (automatic)")
            self._set_state(AgvState.RUNNING_MISSION, "auto-charge")

    def mission_progress(self) -> MissionProgress:
        return self.runner.progress() if self.runner is not None else MissionProgress()

    def _start_goal(self, goal: _Goal, user: str, reason: str) -> tuple[bool, str, dict[str, Any]]:
        ok, msg = self.robot.navigate_to(goal.x, goal.y, goal.theta)
        if not ok:
            return False, msg, {}
        self.goal = goal
        self._agent_alarms.discard("NAV-GOAL-FAILED")
        self._clear_alarm("NAV-GOAL-FAILED")
        self._set_state(AgvState.RUNNING_MISSION, f"{reason} {goal.label}", user)
        return True, "goal accepted", {}

    def _stop_mapping(self, p: dict[str, Any], user: str) -> tuple[bool, str, dict[str, Any]]:
        if not self.mapping:
            return False, "mapping is not running", {}
        self._end_explore("map is being saved")
        map_id = str(p.get("map_id", ""))
        version = self.store.next_version(ConfigKind.MAP, map_id) if map_id else 0
        doc, msg = self.robot.stop_mapping(map_id, str(p.get("name", "")), version)
        if doc is None:
            return False, msg, {}
        ok, smsg = self.store.put(ConfigKind.MAP, doc.map_id, doc.version, doc.to_wire(), doc.checksum)
        if not ok:
            return False, smsg, {}
        self.mapping = False
        self.explorer = Explorer(self.params.explore)
        aok, amsg = self.robot.activate_map(doc)
        if aok:
            self.store.set_active(ConfigKind.MAP, doc.map_id)
        self._event("mapping", f"map {doc.map_id} v{doc.version} saved ({doc.width}x{doc.height} px)", user)
        return True, "map saved" + ("" if aok else f"; localization not started: {amsg}"), {
            "map_id": doc.map_id, "version": doc.version, "width": doc.width, "height": doc.height,
            "checksum": doc.checksum}

    # ------------------------------------------------------------------ auto mapping
    def _watched(self) -> bool:
        return self.now - self._watched_t <= self.params.explore_watch_s

    def _start_explore(self, user: str) -> tuple[bool, str, dict[str, Any]]:
        if not self.params.autonomy:
            return False, "self-driving is switched off on this robot: map by driving it by hand", {}
        if self.explorer.active:
            return False, "auto mapping is already running", {}
        if self.state is not AgvState.IDLE:
            return False, f"cannot start auto mapping in {self.state.value}" + (
                ": release manual control first" if self.state is AgvState.MANUAL else ""), {}
        if not self.view.contactor_closed:
            return False, "enable motion first", {}
        if not self._watched():
            return False, "auto mapping needs the Fleet Control Station app to stay connected", {}
        if self.docked:
            return False, f"docked at {self.docked}: undock first", {}
        if not self.mapping:
            ok, msg = self.robot.start_mapping()
            if not ok:
                return False, msg, {}
            self.mapping = True
        self._end_run("replaced by auto mapping")
        self._clear_sticky()
        self.goal = None
        self.explorer = Explorer(self.params.explore)
        self.explorer.start(self.now)
        self.view.frontiers = None  # of an earlier map
        self._set_state(AgvState.RUNNING_MISSION, "auto mapping", user)
        self._event("mapping", "auto mapping started", user)
        return True, "auto mapping started", {}

    def _end_explore(self, reason: str, idle: bool = True) -> bool:
        """Stop driving by itself (the map stays). False when auto mapping was not running."""
        if not self.explorer.active:
            return False
        self.explorer.stop(reason)
        self._explore_over(idle)
        return True

    def _explore_over(self, idle: bool = True) -> None:
        self.robot.cancel_navigation()
        done = self.explorer.phase is AutoMap.DONE
        self._event("mapping", f"auto mapping {'finished' if done else 'stopped'}: {self.explorer.note}")
        if idle and self.state is AgvState.RUNNING_MISSION:
            self._set_state(AgvState.IDLE, "auto mapping ended")

    def _tick_explore(self) -> None:
        ex, v = self.explorer, self.view
        if not ex.active:
            return
        if not v.contactor_closed:
            self._end_explore("motion was disabled")
        elif not self._watched():
            self._end_explore("the Fleet Control Station app is no longer connected")
        elif self.rule_effect.hold:
            self._end_explore("a detection rule stopped the robot")
        elif ex.phase is AutoMap.RUNNING and not v.nav_ready:
            self._end_explore("navigation stopped running")
        if not ex.active:
            return
        if ex.wants_map(self.now) and self.mapping:
            self.robot.look_for_frontiers(self.params.explore)
        out = ex.tick(self.now, v.nav_ready and v.pose_ok and v.frontiers is not None, v.nav_result, v.frontier_map,
                      v.frontiers)
        if not ex.active:
            self._explore_over()
        elif out == "cancel":
            self.robot.cancel_navigation()
        elif isinstance(out, tuple):
            x, y = out
            ok, msg = self.robot.navigate_to(x, y, math.atan2(y - v.pose[1], x - v.pose[0]))
            if not ok:
                self._end_explore(msg)

    def _tick_scan_odometry(self) -> None:
        """Without matching scans nobody knows how the robot moves: end autonomous driving (no auto-resume)."""
        p = self.params
        if not p.scan_odometry or (self.view.scan_odom_ok and self.view.scan_odom_age_s <= p.scan_timeout_s):
            self._scan_odom_good_t = self.now
            return
        starting = self.explorer.phase is AutoMap.STARTING  # restarted together with SLAM
        if self.state is not AgvState.RUNNING_MISSION or starting or \
                self.now - self._scan_odom_good_t <= p.scan_odometry_lost_s:
            return
        reason = "the LiDAR scans no longer show how the robot moves"
        if self._end_explore(reason):
            return
        self._event("mission", f"stopped: {reason}")
        self._pause_run(reason)
        self.robot.cancel_navigation()
        self.goal = None
        paused = self.runner is not None and self.runner.state is MissionRunState.PAUSED
        self._set_state(AgvState.PAUSED if paused else AgvState.IDLE, reason)

    def handle_video(self, req: VideoRequest, now: float) -> VideoReply:
        """Start / keep alive / stop a camera stream (WebRTC via MediaMTX). Streams run only while someone watches:
        they stop `video_keepalive_s` after the last start or keepalive (see tick)."""
        self.now = now

        def reply(ok: bool, message: str, url: str = "") -> VideoReply:
            return VideoReply(agv_id=self.agv_id, stamp=now, request_id=req.request_id, ok=ok, whep_url=url,
                              message=message)

        if req.camera not in self.params.cameras:
            return reply(False, f"unknown camera {req.camera!r} (have {', '.join(self.params.cameras)})")
        if req.action is VideoAction.STOP:
            if self.video_requests.pop(req.camera, None) is not None:
                self.robot.stop_video(req.camera)
            return reply(True, "stopped")
        ok, path = self.robot.start_video(req.camera)
        if not ok:
            self.video_requests.pop(req.camera, None)
            return reply(False, path)
        first = req.camera not in self.video_requests
        self.video_requests[req.camera] = now
        if first:
            self._event("video", f"camera {req.camera} streaming", camera=req.camera)
        host = self.params.video_host or self.link.ip or "127.0.0.1"
        return reply(True, "streaming", f"http://{host}:{self.params.video_port}/{path}/whep")

    def _expire_video(self, now: float) -> None:
        for camera, last in list(self.video_requests.items()):
            if now - last > self.params.video_keepalive_s:
                del self.video_requests[camera]
                self.robot.stop_video(camera)
                self._event("video", f"camera {camera} stream stopped (no viewer)", camera=camera)

    def handle_teleop(self, msg: TeleopMsg, now: float) -> bool:
        """Accept teleop only from the control holder in MANUAL (rule 5)."""
        if self.state is not AgvState.MANUAL or not self.control_session or msg.session_id != self.control_session:
            return False
        self.last_teleop = now
        if not msg.deadman:
            self.teleop_target = (0.0, 0.0, 0.0)
        else:
            limit = min(self.speed_limit, self.limits.manual_max_speed_m_s)
            self.teleop_target = clamp_velocity(msg.vx, msg.vy, msg.wz, limit, self.limits.max_yaw_rate_rad_s)
        return True

    def stop_all(self, user: str, now: float) -> None:
        if not self.estop_latched:
            self.handle_command(CommandRequest(command=CommandName.SOFT_ESTOP, user=user, role=Role.OPERATOR), now)

    def handle_config(self, req: ConfigRequest, now: float) -> ConfigReply:
        self.now = now

        def reply(ok: bool, message: str = "", **kw: Any) -> ConfigReply:
            return ConfigReply(agv_id=self.agv_id, stamp=now, request_id=req.request_id, ok=ok, message=message, **kw)

        kind = req.kind
        if req.op is ConfigOp.LIST:
            return reply(True, items=self.store.items(kind))
        if req.op is ConfigOp.GET:
            doc = self.store.get(kind, req.doc_id)
            if doc is None:
                return reply(False, f"no {kind.value} {req.doc_id!r}")
            return reply(True, doc_id=doc.doc_id, version=doc.version, checksum=doc.checksum, body=doc.body)
        if req.op is ConfigOp.ACTIVATE:
            return self._activate(req, reply)
        # PUT
        if not Role(req.role).allows(Role.ENGINEER):
            return reply(False, "publishing configuration needs role engineer")
        if req.body is None:
            return reply(False, "empty body")
        doc_id, version, checksum = req.doc_id, req.version, ""
        parsed = None
        if kind in ConfigStore.PARSED_KINDS:
            if not isinstance(req.body, dict):
                return reply(False, "body must be a document map")
            err, parsed = parse_document(kind, req.body, self.graph)
            if parsed is None:
                return reply(False, err)
            doc_id, version, checksum = identity(parsed)
        ok, msg = self.store.put(kind, doc_id, version, req.body, checksum, req.force)
        if not ok:
            return reply(False, msg)
        if isinstance(parsed, RouteGraph) and self.state is not AgvState.RUNNING_MISSION and not (
                self.runner is not None and self.runner.active):
            self.graph = parsed  # activate now; while driving it stays staged until ACTIVATE
            self.store.set_active(kind, doc_id)
        elif isinstance(parsed, MissionProgram):
            self.missions[parsed.mission_id] = parsed
        elif isinstance(parsed, Roster):
            self.roster = parsed
        elif isinstance(parsed, DetectionRules):
            self.rules.set_rules(parsed.rules)
        elif isinstance(parsed, ParamSet):
            self._apply_tuning(parsed, req.user)
        self._event("config", f"{kind.value} {doc_id} v{version} stored", req.user)
        return reply(True, "stored", doc_id=doc_id, version=version, checksum=checksum)

    def _activate(self, req: ConfigRequest, reply: Any) -> ConfigReply:
        doc = self.store.get(req.kind, req.doc_id)
        if doc is None or not isinstance(doc.body, dict):
            return reply(False, f"no {req.kind.value} {req.doc_id!r} stored")  # type: ignore[no-any-return]
        if req.kind is ConfigKind.ROUTE_GRAPH:
            graph = RouteGraph.model_validate(doc.body)
            if self.runner is not None and self.runner.active:
                self.pending_graph = graph  # never swap graphs under a running mission
                self.store.set_active(req.kind, req.doc_id)
                self._event("config", f"route graph {req.doc_id} staged: activates when the mission ends or "
                                      "pauses", req.user)
                return reply(True, "staged until the mission ends", doc_id=doc.doc_id,  # type: ignore[no-any-return]
                             version=doc.version)
            self.graph = graph
        elif req.kind is ConfigKind.MAP:
            if self.mapping:
                return reply(False, "stop mapping before activating a map")  # type: ignore[no-any-return]
            if self.state in RUN_STATES:
                return reply(False, "cannot change the map while driving a goal")  # type: ignore[no-any-return]
            ok, msg = self.robot.activate_map(MapDoc.model_validate(doc.body))
            if not ok:
                return reply(False, msg)  # type: ignore[no-any-return]
        else:
            return reply(False, "activate supports route graphs and maps")  # type: ignore[no-any-return]
        self.store.set_active(req.kind, req.doc_id)
        self._event("config", f"{req.kind.value} {req.doc_id} activated", req.user)
        return reply(True, "activated", doc_id=doc.doc_id, version=doc.version)  # type: ignore[no-any-return]

    # ------------------------------------------------------------------ AGV -> PC
    def status(self) -> AgvStatus:
        v = self.view
        return AgvStatus(
            agv_id=self.agv_id, stamp=self.now, state=self.state,
            pose=Pose2D(x=v.pose[0], y=v.pose[1], theta=v.pose[2]),
            velocity=Velocity2D(vx=v.velocity[0], vy=v.velocity[1], wz=v.velocity[2]),
            battery=Battery(pct=max(0.0, min(100.0, v.battery_pct)), voltage_v=max(0.0, v.battery_v),
                            current_a=v.battery_a, charging=v.charging),
            motion_enabled=v.contactor_closed, estop_latched=self.estop_latched, speed_limit_m_s=self.speed_limit,
            map_id=self.store.active_id(ConfigKind.MAP), mapping=self.mapping,
            auto_map=self.explorer.phase, auto_map_note=self.explorer.note,
            route_graph_version=self.graph.version if self.graph else 0,
            loaded=self.loaded, localization_score=max(0.0, min(1.0, v.localization_score)),
            fault_bits=v.fault_bits, active_alarms=len(self.alarms), control_session=self.control_session,
            link=self.link, steering_rad=list(v.steering_rad), mission=self.mission_progress(),
        )

    def info(self) -> AgvInfo:
        return AgvInfo(agv_id=self.agv_id, stamp=self.now, name=self.name, sw_version=self.params.sw_version,
                       capabilities=list(self.params.capabilities), cameras=list(self.params.cameras),
                       link=self.link, simulated=self.params.simulated)

    def path(self) -> PathMsg:
        if self.runner is not None and self.runner.active and self.runner.board.path:
            pts = self.runner.board.path
        else:
            pts = self.view.path if self.state is AgvState.RUNNING_MISSION else []
        step = max(1, math.ceil(len(pts) / MAX_PATH_POSES))
        poses = [Pose2D(x=x, y=y, theta=t) for x, y, t in pts[::step]][:MAX_PATH_POSES]
        return PathMsg(agv_id=self.agv_id, stamp=self.now, poses=poses)

    def health(self, sample: SystemSample | None) -> HealthReport:
        v, p = self.view, self.params

        def age_check(name: str, age: float, limit: float, ok_msg: str) -> HealthCheck:
            if math.isinf(age):
                return HealthCheck(name=name, level=HealthLevel.ERROR, message="no data")
            level = HealthLevel.OK if age <= limit else HealthLevel.ERROR
            return HealthCheck(name=name, level=level, message=ok_msg if level is HealthLevel.OK else
                               f"last message {age:.1f} s ago", value=round(age, 3))

        codes = sorted(self._fault_codes(v))
        checks = [
            age_check("base_driver", v.base_age_s, p.base_timeout_s, "base driver running"),
            HealthCheck(name="mega_link", level=HealthLevel.OK if v.base_link_ready else HealthLevel.ERROR,
                        message="ready" if v.base_link_ready else (v.base_link_fault or "not ready")),
            HealthCheck(name="mega_faults", level=HealthLevel.ERROR if set(codes) & STOPPING_CODES
                        else HealthLevel.WARN if codes else HealthLevel.OK,
                        message=", ".join(codes) or "none", value=float(v.fault_bits)),
            HealthCheck(name="steering_homed", level=HealthLevel.OK if v.homed else
                        HealthLevel.ERROR if v.homing_failed else HealthLevel.WARN,
                        message="homed" if v.homed else f"homing state {list(v.homing_state)}"),
            HealthCheck(name="hub_motors", level=HealthLevel.ERROR if any(v.motor_faults) else HealthLevel.OK,
                        message=f"fault flags {list(v.motor_faults)}" if any(v.motor_faults) else "ok"),
            age_check("lidar", v.scan_age_s, p.scan_timeout_s, "scan received") if p.lidar_fitted else
            HealthCheck(name="lidar", level=HealthLevel.OK, message="not fitted (test bot)"),
            age_check("odometry", v.odom_age_s, 0.5, "odometry received"),
            age_check("imu", v.imu_age_s, 0.5, "IMU received"),
            *([HealthCheck(name="scan_odometry", level=HealthLevel.OK if v.scan_odom_ok and v.scan_odom_age_s <=
                           p.scan_timeout_s else HealthLevel.WARN, message="movement measured by the LiDAR" if
                           v.scan_odom_ok and v.scan_odom_age_s <= p.scan_timeout_s else "LiDAR scans do not match")]
              if p.scan_odometry else []),
            HealthCheck(name="navigation", level=HealthLevel.OK, message="manual drive only (self-driving is off)")
            if not p.autonomy else
            HealthCheck(name="navigation", level=HealthLevel.OK if v.nav_ready else
                        HealthLevel.ERROR if v.nav_expected else HealthLevel.WARN,
                        message="Nav2 ready" if v.nav_ready else
                        "Nav2 not available" if v.nav_expected else "no map yet: map the site first"),
            HealthCheck(name="localization", level=HealthLevel.OK if v.pose_ok or self.mapping else HealthLevel.WARN,
                        message="mapping" if self.mapping else ("localized" if v.pose_ok else "no map pose"),
                        value=round(v.localization_score, 3)),
            HealthCheck(name="battery", level=HealthLevel.WARN if 0 < v.battery_pct < p.battery_low_pct
                        else HealthLevel.OK, message=f"{v.battery_pct:.0f} % {v.battery_v:.2f} V",
                        value=round(v.battery_pct, 1)),
        ]
        report = HealthReport(agv_id=self.agv_id, stamp=self.now, checks=checks)
        if sample is not None:
            checks.append(HealthCheck(
                name="cpu_temp", level=HealthLevel.WARN if sample.cpu_temp_c >= p.cpu_hot_c else HealthLevel.OK,
                message=f"{sample.cpu_temp_c:.0f} C" if sample.cpu_temp_c else "unknown", value=sample.cpu_temp_c))
            checks.append(HealthCheck(
                name="disk", level=HealthLevel.WARN if sample.disk_pct >= p.disk_full_pct else HealthLevel.OK,
                message=f"{sample.disk_pct:.0f} % used", value=round(sample.disk_pct, 1)))
            report = report.model_copy(update={
                "checks": checks, "cpu_pct": max(0.0, min(100.0, sample.cpu_pct)), "cpu_temp_c": sample.cpu_temp_c,
                "mem_pct": max(0.0, min(100.0, sample.mem_pct)), "disk_pct": max(0.0, min(100.0, sample.disk_pct)),
                "uptime_s": max(0.0, sample.uptime_s)})
        return report

    def active_alarm_msgs(self) -> list[AlarmMsg]:
        return list(self.alarms.values())

    def drain_outbox(self) -> list[Envelope]:
        out = list(self.outbox)
        self.outbox.clear()
        return out

    def query_logs(self, since: float, until: float | None, min_level: LogLevel, max_records: int) -> list[LogRecord]:
        order = list(LogLevel)
        lo = order.index(min_level)
        out = [r for r in self.logs if r.stamp >= since and (until is None or r.stamp <= until)
               and order.index(r.level) >= lo]
        return out[-max_records:]

