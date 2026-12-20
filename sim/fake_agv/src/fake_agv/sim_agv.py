"""One simulated AGV: state machine, kinematics, mission runner, faults. Pure logic, no I/O.

Time is passed in explicitly (`now`, `dt`) so tests are deterministic.
The safety behaviour mirrors CLAUDE.md hard rules: latched soft E-stop released only by
engineer/admin, no auto-resume, manual dead-man, control lock, clamped limits.
"""

from __future__ import annotations

import math
import re
from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from fleet_api.faults import encode_fault_codes, lookup
from fleet_api.formats import MissionProgram, NodeType, RouteGraph, StepType, ValidationResult
from fleet_api.journal import Journal, TrackRecorder
from fleet_api.limits import SafetyLimits, clamp_velocity
from fleet_api.maps import MapDoc
from fleet_api.models import (
    COMMAND_MIN_ROLE,
    AgvInfo,
    AgvState,
    AgvStatus,
    AlarmMsg,
    Battery,
    CommandName,
    CommandReply,
    CommandRequest,
    ConfigItem,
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
    LiveMapMsg,
    LogLevel,
    LogRecord,
    MissionProgress,
    MissionRunState,
    PathMsg,
    Pose2D,
    Role,
    ScanMsg,
    Severity,
    SonarMsg,
    TeleopMsg,
    TrackSample,
    Velocity2D,
)
from fleet_api.params import TUNING_DOC_ID, ParamSet

from .kinematics import integrate_pose, limit_accel, swerve_ik, wrap_angle
from .mapping import LiveMap, generate_map
from .planner import PathPoint, nearest_node, shortest_path
from .sensors import Room, cast, to_mm

SW_VERSION = "fake_agv 0.1.0"
_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,32}$")


def _document_identity(doc: RouteGraph | MissionProgram | MapDoc) -> tuple[str, int, str]:
    if isinstance(doc, RouteGraph):
        return doc.graph_id, doc.version, doc.checksum
    if isinstance(doc, MapDoc):
        return doc.map_id, doc.version, doc.checksum
    return doc.mission_id, doc.version, doc.checksum


class FaultKind(StrEnum):
    ESTOP_BUTTON = "estop"  # hardware E-stop pressed (contactor opens)
    BUMPER = "bumper"
    LIDAR = "lidar"
    ARDUINO = "arduino"  # Arduino link lost
    MOTOR = "motor"
    BATTERY_LOW = "battery_low"  # forces the battery to a low level
    COMM_DROP = "comm_drop"  # AGV disappears from the network (handled by the fleet I/O)


FAULT_ALARM = {
    FaultKind.ESTOP_BUTTON: "ESTOP-A",
    FaultKind.BUMPER: "BUMPER",
    FaultKind.LIDAR: "LIDAR-FAIL",
    FaultKind.ARDUINO: "ARDUINO-LINK",
    FaultKind.MOTOR: "MOTOR-FAULT",
}
STOPPING_FAULTS = {
    FaultKind.ESTOP_BUTTON,
    FaultKind.BUMPER,
    FaultKind.ARDUINO,
    FaultKind.MOTOR,
    FaultKind.LIDAR,
}
LATCHING_FAULTS = {FaultKind.ESTOP_BUTTON, FaultKind.BUMPER, FaultKind.MOTOR}


@dataclass(frozen=True)
class SimParams:
    """Simulator parameters (units in names). Not real hardware facts."""

    track_m: float = 0.40  # TODO(hardware): real distance between the two hub modules
    footprint_radius_m: float = 0.37
    max_yaw_accel_rad_s2: float = 2.0
    heading_gain: float = 1.5
    goal_tolerance_m: float = 0.08
    booting_s: float = 1.0
    homing_s: float = 2.0
    auto_enable_motion: bool = True
    battery_start_pct: float = 90.0
    battery_drain_moving_pct_s: float = 0.010
    battery_drain_idle_pct_s: float = 0.002
    battery_charge_pct_s: float = 0.08
    battery_low_pct: float = 20.0
    battery_forced_low_pct: float = 15.0
    pack_voltage_full_v: float = 16.8
    pack_voltage_empty_v: float = 13.2
    follow_stop_distance_m: float = 1.2  # sim-only anti-overlap, not the real traffic layer
    follow_cone_rad: float = math.radians(50)
    scan_points: int = 180
    lidar_max_range_m: float = 12.0
    sonar_max_range_m: float = 4.0
    sonar_angles_rad: tuple[float, ...] = tuple(math.radians(a) for a in range(0, 360, 45))  # TODO(hardware)
    log_buffer: int = 5000


@dataclass
class _Plan:
    points: list[PathPoint]
    index: int = 1  # next point to reach


@dataclass
class _MissionRun:
    program: MissionProgram
    step: int = 0
    loops_done: int = 0
    step_started: float = 0.0
    plan: _Plan | None = None
    state: MissionRunState = MissionRunState.RUNNING
    charging_detour: list[tuple[str, float]] = field(default_factory=list)  # (node, resume_pct)


class SimAgv:
    def __init__(
        self,
        agv_id: int,
        name: str,
        pose: tuple[float, float, float],
        now: float,
        params: SimParams | None = None,
        limits: SafetyLimits | None = None,
        room: Room | None = None,
    ) -> None:
        self.agv_id = agv_id
        self.name = name
        self.p = params or SimParams()
        self.limits = limits or SafetyLimits()
        self.room = room or Room()
        self.x, self.y, self.theta = pose
        self.v = (0.0, 0.0, 0.0)
        self.state = AgvState.BOOTING
        self.state_since = now
        self.motion_enabled = False
        self.estop_latched = False
        self.speed_limit = self.limits.max_speed_m_s
        self.battery_pct = self.p.battery_start_pct
        self.charging = False
        self.loaded = False
        self.faults: set[FaultKind] = set()
        self.latched: set[FaultKind] = set()
        self.alarms: dict[str, AlarmMsg] = {}
        self.control_session = ""
        self.teleop_target = (0.0, 0.0, 0.0)
        self.last_teleop = -math.inf
        self.signals: set[str] = set()
        self.graph: RouteGraph | None = None
        self.missions: dict[str, MissionProgram] = {}
        self.configs: dict[ConfigKind, dict[str, dict[str, Any] | bytes]] = {k: {} for k in ConfigKind}
        self.versions: dict[tuple[ConfigKind, str], int] = {}
        self.run: _MissionRun | None = None
        self.goto: _Plan | None = None
        self.mapping = False
        self._live_map: LiveMap | None = None
        self.active_map_id = ""
        self.current_node = ""
        self.current_lane = ""
        self.steering = (0.0, 0.0)
        self.boot_time = now
        self.outbox: deque[Envelope] = deque()
        self.logs: deque[LogRecord] = deque(maxlen=self.p.log_buffer)
        self.journal: Journal | None = None  # durable events / logs / track like the real agent (P4.2)
        self._track = TrackRecorder()
        self._now = now
        self._log(LogLevel.INFO, "agent", "booting")

    # ------------------------------------------------------------ helpers

    def _log(self, level: LogLevel, source: str, message: str) -> None:
        rec = LogRecord(stamp=self._now, level=level, source=source, message=message)
        self.logs.append(rec)
        if self.journal is not None and level is not LogLevel.DEBUG:
            self.journal.append(self._now, log=rec)

    def _event(self, kind: str, message: str, user: str = "", **data: Any) -> None:
        self.outbox.append(
            EventMsg(agv_id=self.agv_id, stamp=self._now, kind=kind, message=message, user=user, data=data)
        )
        if self.journal is not None:
            self.journal.append(
                self._now, event=JournalEvent(kind=kind, message=message, user=user, data=data)
            )
        self._log(LogLevel.INFO, "agent", f"{kind}: {message}" + (f" (by {user})" if user else ""))

    def _set_state(self, state: AgvState, reason: str, user: str = "") -> None:
        if state is self.state:
            return
        old = self.state
        self.state = state
        self.state_since = self._now
        self._event("state", f"{old.value} -> {state.value}: {reason}", user, old=old.value, new=state.value)

    def _raise_alarm(self, code: str) -> None:
        if code in self.alarms:
            return
        d = lookup(code)
        assert d is not None, f"alarm code {code} missing from fleet_api.faults"
        msg = AlarmMsg(
            agv_id=self.agv_id,
            stamp=self._now,
            code=d.code,
            severity=d.severity,
            message=d.title,
            suggested_fix=d.fix_text,
            active=True,
        )
        self.alarms[code] = msg
        self.outbox.append(msg)
        level = LogLevel.WARNING if d.severity in (Severity.INFO, Severity.WARNING) else LogLevel.ERROR
        self._log(level, "alarm", f"{d.code}: {d.title}")

    def _clear_alarm(self, code: str) -> None:
        msg = self.alarms.pop(code, None)
        if msg is not None:
            self.outbox.append(msg.model_copy(update={"active": False, "stamp": self._now}))

    @property
    def moving_allowed(self) -> bool:
        return (
            self.motion_enabled
            and not self.estop_latched
            and not (self.faults & STOPPING_FAULTS)
            and not self.latched
        )

    # ------------------------------------------------------------ faults

    def inject_fault(self, kind: FaultKind) -> None:
        if kind in self.faults:
            return
        self.faults.add(kind)
        self._log(LogLevel.WARNING, "sim", f"fault injected: {kind.value}")
        if kind is FaultKind.BATTERY_LOW:
            self.battery_pct = min(self.battery_pct, self.p.battery_forced_low_pct)
        if kind in LATCHING_FAULTS:
            self.latched.add(kind)
        if code := FAULT_ALARM.get(kind):
            self._raise_alarm(code)
        if kind in STOPPING_FAULTS:
            self.v = (0.0, 0.0, 0.0)  # contactor open / motors stop
            self.motion_enabled = False
            if kind is FaultKind.ESTOP_BUTTON:
                self._set_state(AgvState.ESTOP, "hardware E-stop")
            else:
                self._set_state(AgvState.FAULT, f"fault {kind.value}")
            self._pause_mission()
            self._drop_control("fault")

    def clear_fault(self, kind: FaultKind) -> None:
        """The physical cause is gone (button released, link back). Latched faults still need clear_faults."""
        if kind not in self.faults:
            return
        self.faults.discard(kind)
        self._log(LogLevel.INFO, "sim", f"fault cause removed: {kind.value}")
        if kind not in LATCHING_FAULTS and (code := FAULT_ALARM.get(kind)):
            self._clear_alarm(code)
        if (
            kind in (FaultKind.ARDUINO, FaultKind.LIDAR)
            and self.state is AgvState.FAULT
            and not self.latched
            and not (self.faults & STOPPING_FAULTS)
        ):
            self._set_state(AgvState.IDLE, f"{kind.value} restored")

    # ------------------------------------------------------------ commands

    def handle_command(self, req: CommandRequest, now: float) -> CommandReply:
        self._now = now
        required = COMMAND_MIN_ROLE[req.command]
        if not req.role.allows(required):
            ok, msg = False, f"{req.command.value} needs role {required.value}"
        elif self.state in (AgvState.BOOTING,) and req.command is not CommandName.PING:
            ok, msg = False, "AGV is booting"
        else:
            try:
                ok, msg, data = self._dispatch(req)
            except (KeyError, TypeError, ValueError) as exc:
                ok, msg, data = False, f"bad parameters: {exc}", {}
            reply = CommandReply(
                agv_id=self.agv_id,
                stamp=now,
                request_id=req.request_id,
                ok=ok,
                message=msg,
                state=self.state,
                data=data,
            )
            self._event(
                "command",
                f"{req.command.value}: {'ok' if ok else 'rejected'} {msg}".strip(),
                req.user,
                command=req.command.value,
                ok=ok,
                role=req.role.value,
            )
            return reply
        self._event(
            "command",
            f"{req.command.value}: rejected {msg}",
            req.user,
            command=req.command.value,
            ok=False,
            role=req.role.value,
        )
        return CommandReply(
            agv_id=self.agv_id, stamp=now, request_id=req.request_id, ok=ok, message=msg, state=self.state
        )

    def _dispatch(self, req: CommandRequest) -> tuple[bool, str, dict[str, Any]]:
        c, p, user = req.command, req.params, req.user
        if c is CommandName.PING:
            return True, "pong", {"agv_stamp": self._now}
        if c is CommandName.SOFT_ESTOP:
            self.estop_latched = True
            self.motion_enabled = False
            self.v = (0.0, 0.0, 0.0)
            self._pause_mission()
            self._drop_control("soft E-stop")
            self._set_state(AgvState.ESTOP, "soft E-stop", user)
            self._raise_alarm("ESTOP-SOFT")
            return True, "soft E-stop latched", {}
        if c is CommandName.RELEASE_ESTOP:
            if not self.estop_latched and self.state is not AgvState.ESTOP:
                return False, "no E-stop latched", {}
            if FaultKind.ESTOP_BUTTON in self.faults:
                return False, "hardware E-stop still pressed", {}
            if FaultKind.ESTOP_BUTTON in self.latched:
                return False, "clear the hardware E-stop fault first", {}
            self.estop_latched = False
            self._clear_alarm("ESTOP-SOFT")
            self._set_state(AgvState.IDLE, "E-stop released", user)  # never auto-resumes
            return True, "released; motion stays disabled until enabled", {}
        if c is CommandName.CLEAR_FAULTS:
            cleared = [k for k in self.latched if k not in self.faults]
            for k in cleared:
                self.latched.discard(k)
                if code := FAULT_ALARM.get(k):
                    self._clear_alarm(code)
            if self.latched or self.faults & STOPPING_FAULTS:
                return (
                    False,
                    "faults still active: " + ", ".join(sorted(f.value for f in self.faults | self.latched)),
                    {},
                )
            if self.state in (AgvState.FAULT, AgvState.ESTOP) and not self.estop_latched:
                self._set_state(AgvState.IDLE, "faults cleared", user)
            return True, f"cleared {len(cleared)} fault(s)", {}
        if c is CommandName.ENABLE_MOTION:
            if self.state not in (
                AgvState.IDLE,
                AgvState.PAUSED,
                AgvState.RUNNING_MISSION,
                AgvState.MANUAL,
                AgvState.CHARGING,
            ):
                return False, f"cannot enable motion in {self.state.value}", {}
            if self.estop_latched or self.latched or self.faults & STOPPING_FAULTS:
                return False, "E-stop or fault active", {}
            self.motion_enabled = True
            return True, "motion enabled", {}
        if c is CommandName.DISABLE_MOTION:
            self.motion_enabled = False
            return True, "motion disabled", {}
        if c is CommandName.PAUSE:
            if self.state is not AgvState.RUNNING_MISSION:
                return False, f"nothing to pause in {self.state.value}", {}
            self._set_state(AgvState.PAUSED, "paused", user)
            if self.run:
                self.run.state = MissionRunState.PAUSED
            return True, "paused", {}
        if c is CommandName.RESUME:
            if self.state is AgvState.ESTOP or self.estop_latched:
                return False, "release the E-stop first", {}
            resumable = self.state is AgvState.PAUSED or (
                self.state is AgvState.IDLE and (self.run is not None or self.goto is not None)
            )
            if not resumable:
                return False, f"nothing to resume in {self.state.value}", {}
            if self.run:
                self.run.state = MissionRunState.RUNNING
                self.run.plan = None  # replan from where we are
            self._set_state(AgvState.RUNNING_MISSION, "resumed", user)
            return True, "resumed", {}
        if c is CommandName.SET_SPEED_LIMIT:
            value = float(p["speed_limit_m_s"])
            if not math.isfinite(value) or value <= 0:
                return False, "speed limit must be > 0", {}
            self.speed_limit = min(value, self.limits.max_speed_m_s)
            return True, f"speed limit {self.speed_limit:.2f} m/s", {"applied_m_s": self.speed_limit}
        if c in (CommandName.GOTO_NODE, CommandName.GOTO_POSE, CommandName.START_MISSION):
            if self.state not in (AgvState.IDLE, AgvState.PAUSED, AgvState.RUNNING_MISSION):
                return False, f"cannot start motion tasks in {self.state.value}", {}
            if c is CommandName.START_MISSION:
                mid = str(p["mission_id"])
                program = self.missions.get(mid)
                if program is None:
                    return False, f"unknown mission {mid}", {}
                if self.graph is None:
                    return False, "no route graph loaded", {}
                self.goto = None
                self.run = _MissionRun(program=program, step_started=self._now)
                self._set_state(AgvState.RUNNING_MISSION, f"mission {mid}", user)
                return True, f"mission {mid} started", {}
            plan = self._plan_goto(p, c)
            if plan is None:
                return False, "no path to goal", {}
            self.run = None
            self.goto = plan
            self._set_state(AgvState.RUNNING_MISSION, f"{c.value}", user)
            return True, "goal accepted", {}
        if c is CommandName.CANCEL_MISSION:
            if self.run is None and self.goto is None:
                return False, "no mission running", {}
            if self.run:
                self.run.state = MissionRunState.CANCELLED
            self.run, self.goto = None, None
            if self.state in (AgvState.RUNNING_MISSION, AgvState.PAUSED, AgvState.CHARGING):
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
            self.teleop_target = (0.0, 0.0, 0.0)
            self._set_state(AgvState.MANUAL, "manual control", user)
            return True, "control acquired", {}
        if c is CommandName.RELEASE_CONTROL:
            if self.control_session != str(p["session_id"]):
                return False, "not the control holder", {}
            self._drop_control("released")
            return True, "control released", {}
        if c is CommandName.START_MAPPING:
            if p.get("auto"):
                return False, "auto mapping needs the full robot simulation (scripts/robot.ps1 sim-serve)", {}
            if self.mapping:
                return False, "mapping already running", {}
            if self.state not in (AgvState.IDLE, AgvState.MANUAL, AgvState.PAUSED):
                return False, f"cannot start mapping in {self.state.value}", {}
            self.mapping = True
            self._live_map = LiveMap(self.room)
            return True, "mapping started (simulated)", {}
        if c is CommandName.STOP_MAPPING:
            if not self.mapping:
                return False, "mapping is not running", {}
            map_id = str(p.get("map_id", ""))
            if not _ID_RE.match(map_id):
                return False, "stop_mapping needs a valid map_id (letters, digits, _ or -)", {}
            self.mapping = False
            self._live_map = None
            version = self.versions.get((ConfigKind.MAP, map_id), 0) + 1
            doc = generate_map(self.room, map_id, version, name=str(p.get("name", "")))
            self.configs[ConfigKind.MAP][map_id] = doc.to_wire()
            self.versions[(ConfigKind.MAP, map_id)] = version
            self._event("mapping", f"map {map_id} v{version} saved ({doc.width}x{doc.height} px)", req.user)
            return (
                True,
                "map saved",
                {
                    "map_id": map_id,
                    "version": version,
                    "width": doc.width,
                    "height": doc.height,
                    "checksum": doc.checksum,
                },
            )
        if c is CommandName.HOME_STEERING:
            if self.state not in (AgvState.IDLE, AgvState.FAULT):
                return False, f"cannot home in {self.state.value}", {}
            self._set_state(AgvState.HOMING, "homing requested", user)
            return True, "homing", {}
        if c is CommandName.SELF_TEST:
            return True, "self-test done", {"report": self.health().model_dump(mode="json")}
        if c is CommandName.REBOOT:
            self._reboot(user)
            return True, "rebooting", {}
        return False, f"unsupported command {c.value}", {}

    def _drop_control(self, reason: str) -> None:
        if not self.control_session:
            return
        self.control_session = ""
        self.teleop_target = (0.0, 0.0, 0.0)
        if self.state is AgvState.MANUAL:
            self._set_state(AgvState.IDLE, f"manual control ended ({reason})")

    def _pause_mission(self) -> None:
        if self.run:
            self.run.state = MissionRunState.PAUSED
            self.run.plan = None

    def _reboot(self, user: str) -> None:
        self.v = (0.0, 0.0, 0.0)
        self.motion_enabled = False
        self.run, self.goto = None, None
        self.control_session = ""
        self.state = AgvState.BOOTING  # set directly: the event goes out before the link drops
        self._event("state", "rebooting", user, new=AgvState.BOOTING.value)
        self.state_since = self._now
        self.boot_time = self._now

    def _plan_goto(self, p: dict[str, Any], c: CommandName) -> _Plan | None:
        if c is CommandName.GOTO_POSE:
            x, y = float(p["x"]), float(p["y"])
            if not (math.isfinite(x) and math.isfinite(y)) or not self.room.contains(x, y):
                return None
            return _Plan([PathPoint("", self.x, self.y, "", math.inf), PathPoint("", x, y, "", math.inf)])
        if self.graph is None:
            return None
        return self._plan_to_node(str(p["node_id"]))

    def _plan_to_node(self, node_id: str) -> _Plan | None:
        if self.graph is None:
            return None
        start = nearest_node(self.graph, self.x, self.y)
        if start is None:
            return None
        pts = shortest_path(self.graph, start, node_id)
        if pts is None:
            return None
        # Prepend the current position so the AGV first drives to the start node.
        return _Plan([PathPoint("", self.x, self.y, "", math.inf), *pts])

    def handle_teleop(self, msg: TeleopMsg, now: float) -> bool:
        """Accept teleop only from the control holder in MANUAL (rule 5)."""
        if (
            self.state is not AgvState.MANUAL
            or not self.control_session
            or msg.session_id != self.control_session
        ):
            return False
        self.last_teleop = now
        if not msg.deadman:
            self.teleop_target = (0.0, 0.0, 0.0)
        else:
            self.teleop_target = clamp_velocity(
                msg.vx, msg.vy, msg.wz, self.limits.manual_max_speed_m_s, self.limits.max_yaw_rate_rad_s
            )
        return True

    def stop_all(self, user: str, now: float) -> None:
        self._now = now
        req = CommandRequest(command=CommandName.SOFT_ESTOP, user=user, role=Role.OPERATOR)
        self.handle_command(req, now)

    # ------------------------------------------------------------ config

    def handle_config(self, req: ConfigRequest, now: float) -> ConfigReply:
        self._now = now

        def reply(ok: bool, message: str = "", **kw: Any) -> ConfigReply:
            return ConfigReply(
                agv_id=self.agv_id, stamp=now, request_id=req.request_id, ok=ok, message=message, **kw
            )

        store = self.configs[req.kind]
        if req.op is ConfigOp.LIST:
            items = [
                ConfigItem(
                    doc_id=d, version=self.versions.get((req.kind, d), 0), active=self._is_active(req.kind, d)
                )
                for d in sorted(store)
            ]
            return reply(True, items=items)
        if req.op is ConfigOp.GET:
            if req.doc_id not in store:
                return reply(False, f"no {req.kind.value} {req.doc_id!r}")
            return reply(
                True,
                doc_id=req.doc_id,
                version=self.versions.get((req.kind, req.doc_id), 0),
                body=store[req.doc_id],
            )
        if req.op is ConfigOp.ACTIVATE:
            if req.doc_id not in store:
                return reply(False, f"no {req.kind.value} {req.doc_id!r} stored")
            body = store[req.doc_id]
            assert isinstance(body, dict)
            if req.kind is ConfigKind.ROUTE_GRAPH:
                self.graph = RouteGraph.model_validate(body)
                return reply(True, "activated", doc_id=req.doc_id, version=self.graph.version)
            if req.kind is ConfigKind.MAP:
                self.active_map_id = req.doc_id
                self._event("config", f"map {req.doc_id} activated", req.user)
                return reply(
                    True, "activated", doc_id=req.doc_id, version=self.versions.get((req.kind, req.doc_id), 0)
                )
            return reply(False, "activate supports route graphs and maps")
        # PUT
        if not Role(req.role).allows(Role.ENGINEER):
            return reply(False, "publishing configuration needs role engineer")
        if req.body is None:
            return reply(False, "empty body")
        doc_id, version, checksum = req.doc_id, req.version, ""
        parsed: RouteGraph | MissionProgram | MapDoc | None = None
        if req.kind in (ConfigKind.ROUTE_GRAPH, ConfigKind.MISSION, ConfigKind.MAP):
            if not isinstance(req.body, dict):
                return reply(False, "body must be a document map")
            ok, msg, parsed = self._parse_document(req.kind, req.body)
            if not ok or parsed is None:
                return reply(False, msg)
            doc_id, version, checksum = _document_identity(parsed)
        if req.kind is ConfigKind.PARAMS:  # tunable parameters (P3.6): validated like the real agent
            try:
                ps = ParamSet.model_validate(req.body)
            except ValueError as exc:
                return reply(False, f"invalid params: {exc}")
            doc_id, version = TUNING_DOC_ID, ps.params_version
        # Version check before anything is activated (route_graph_format §4).
        current = self.versions.get((req.kind, doc_id))
        if current is not None and version < current and not req.force:
            return reply(False, f"version {version} is older than stored {current}; use force to roll back")
        if isinstance(parsed, RouteGraph) and self.run is None and self.goto is None:
            self.graph = parsed  # activate now; while driving it would be staged
        elif isinstance(parsed, MissionProgram):
            self.missions[parsed.mission_id] = parsed
        store[doc_id] = req.body
        self.versions[(req.kind, doc_id)] = version
        self._event("config", f"{req.kind.value} {doc_id} v{version} stored", req.user)
        return reply(True, "stored", doc_id=doc_id, version=version, checksum=checksum)

    def _is_active(self, kind: ConfigKind, doc_id: str) -> bool:
        if kind is ConfigKind.MAP:
            return self.active_map_id == doc_id
        return kind is ConfigKind.ROUTE_GRAPH and self.graph is not None and self.graph.graph_id == doc_id

    def _parse_document(
        self, kind: ConfigKind, body: dict[str, Any]
    ) -> tuple[bool, str, RouteGraph | MissionProgram | MapDoc | None]:
        """Validate a document without changing any state."""
        if kind is ConfigKind.ROUTE_GRAPH:
            graph = RouteGraph.model_validate(body)
            if not graph.checksum_ok():
                return False, "ROUTE-CHECKSUM: checksum mismatch", None
            res = graph.validate_graph()
            if not res.ok:
                return False, "; ".join(res.errors), None
            return True, "", graph
        if kind is ConfigKind.MAP:
            m = MapDoc.model_validate(body)
            if not m.checksum_ok():
                return False, "MAP-CHECKSUM: checksum mismatch", None
            return True, "", m
        program = MissionProgram.model_validate(body)
        if not program.checksum_ok():
            return False, "MISSION-CHECKSUM: checksum mismatch", None
        if self.graph is not None:
            mres: ValidationResult = program.validate_against(self.graph)
            if not mres.ok:
                return False, "; ".join(mres.errors), None
        return True, "", program

    def load_local(self, graph: RouteGraph | None, missions: list[MissionProgram]) -> None:
        """Pre-load configuration as if it had been stored on the AGV earlier."""
        if graph is not None:
            self.graph = graph
            self.configs[ConfigKind.ROUTE_GRAPH][graph.graph_id] = graph.to_doc()
            self.versions[(ConfigKind.ROUTE_GRAPH, graph.graph_id)] = graph.version
        for m in missions:
            self.missions[m.mission_id] = m
            self.configs[ConfigKind.MISSION][m.mission_id] = m.to_doc()
            self.versions[(ConfigKind.MISSION, m.mission_id)] = m.version

    # ------------------------------------------------------------ simulation step

    def step(self, dt: float, now: float, peers: list[tuple[float, float]] | None = None) -> None:
        self._now = now
        self._step_state_machine(now)
        self._journal_track(now)
        target = self._target_velocity(now, peers or [])
        if not self.moving_allowed:
            target = (0.0, 0.0, 0.0)
        target = clamp_velocity(
            *target,
            self.speed_limit
            if self.state is not AgvState.MANUAL
            else min(self.speed_limit, self.limits.manual_max_speed_m_s),
            self.limits.max_yaw_rate_rad_s,
        )
        if self.faults & STOPPING_FAULTS:
            self.v = (0.0, 0.0, 0.0)
        else:
            self.v = limit_accel(self.v, target, self.limits.max_accel_m_s2, self.p.max_yaw_accel_rad_s2, dt)
        nx, ny, nth = integrate_pose(self.x, self.y, self.theta, *self.v, dt)
        if self.room.contains(nx, ny):
            self.x, self.y, self.theta = nx, ny, nth
        else:
            self.v = (0.0, 0.0, 0.0)
        left, right = swerve_ik(*self.v, self.p.track_m)
        self.steering = (left.angle_rad, right.angle_rad)
        self._step_battery(dt)

    def _step_state_machine(self, now: float) -> None:
        age = now - self.state_since
        if self.state is AgvState.BOOTING and age >= self.p.booting_s:
            self._set_state(AgvState.HOMING, "boot complete")
        elif self.state is AgvState.HOMING and age >= self.p.homing_s:
            self._set_state(AgvState.IDLE, "steering homed")
            if self.p.auto_enable_motion and not self.estop_latched and not self.latched:
                self.motion_enabled = True
        if self.state is AgvState.MANUAL and now - self.last_teleop > self.limits.deadman_timeout_s:
            self.teleop_target = (0.0, 0.0, 0.0)  # dead-man (rule 5)
        low = self.battery_pct < self.p.battery_low_pct
        if low:
            self._raise_alarm("BATTERY-LOW")
        elif "BATTERY-LOW" in self.alarms and FaultKind.BATTERY_LOW not in self.faults:
            self._clear_alarm("BATTERY-LOW")

    def _step_battery(self, dt: float) -> None:
        if self.charging:
            self.battery_pct = min(100.0, self.battery_pct + self.p.battery_charge_pct_s * dt)
            return
        moving = math.hypot(self.v[0], self.v[1]) > 0.01 or abs(self.v[2]) > 0.01
        drain = self.p.battery_drain_moving_pct_s if moving else self.p.battery_drain_idle_pct_s
        self.battery_pct = max(0.0, self.battery_pct - drain * dt)

    def _target_velocity(self, now: float, peers: list[tuple[float, float]]) -> tuple[float, float, float]:
        if self.state is AgvState.MANUAL:
            return self.teleop_target
        if self.state is not AgvState.CHARGING:
            self.charging = False
        if self.state not in (AgvState.RUNNING_MISSION, AgvState.CHARGING):
            return (0.0, 0.0, 0.0)
        if self.goto is not None:
            v, done = self._follow(self.goto, peers)
            if done:
                self.goto = None
                self._set_state(AgvState.IDLE, "goal reached")
            return v
        if self.run is not None:
            return self._run_mission(now, peers)
        self._set_state(AgvState.IDLE, "nothing to do")
        return (0.0, 0.0, 0.0)

    def _follow(
        self, plan: _Plan, peers: list[tuple[float, float]]
    ) -> tuple[tuple[float, float, float], bool]:
        """Drive through plan points; returns (body velocity, finished)."""
        while plan.index < len(plan.points):
            pt = plan.points[plan.index]
            dist = math.hypot(pt.x - self.x, pt.y - self.y)
            last = plan.index == len(plan.points) - 1
            if dist > (self.p.goal_tolerance_m if last else max(self.p.goal_tolerance_m, 0.25)):
                break
            if pt.node_id:
                self.current_node = pt.node_id
            plan.index += 1
        if plan.index >= len(plan.points):
            return (0.0, 0.0, 0.0), True
        pt = plan.points[plan.index]
        self.current_lane = pt.lane_id
        dx, dy = pt.x - self.x, pt.y - self.y
        dist_goal = math.hypot(dx, dy) + sum(
            math.hypot(b.x - a.x, b.y - a.y)
            for a, b in zip(plan.points[plan.index :], plan.points[plan.index + 1 :], strict=False)
        )
        speed = min(
            self.speed_limit, pt.speed_limit_m_s, math.sqrt(2.0 * self.limits.max_accel_m_s2 * dist_goal)
        )
        heading = math.atan2(dy, dx)
        if self._blocked_ahead(heading, peers):
            speed = 0.0
        # map-frame velocity -> body frame (swerve can move in any direction; turn toward travel too)
        rel = wrap_angle(heading - self.theta)
        vx, vy = speed * math.cos(rel), speed * math.sin(rel)
        wz = self.p.heading_gain * rel if speed > 0 else 0.0
        return (vx, vy, wz), False

    def _blocked_ahead(self, heading: float, peers: list[tuple[float, float]]) -> bool:
        for px, py in peers:
            d = math.hypot(px - self.x, py - self.y)
            if d < self.p.follow_stop_distance_m + self.p.footprint_radius_m:
                bearing = wrap_angle(math.atan2(py - self.y, px - self.x) - heading)
                if abs(bearing) < self.p.follow_cone_rad:
                    return True
        return False

    def _run_mission(self, now: float, peers: list[tuple[float, float]]) -> tuple[float, float, float]:
        run = self.run
        assert run is not None
        if run.state is not MissionRunState.RUNNING and run.state is not MissionRunState.WAITING:
            return (0.0, 0.0, 0.0)
        # Charging detour inserted by a charge_below_pct rule.
        if run.charging_detour:
            node, resume = run.charging_detour[0]
            if self.state is AgvState.CHARGING:
                if self.battery_pct >= resume:
                    self.charging = False
                    run.charging_detour.pop(0)
                    run.plan = None
                    self._set_state(AgvState.RUNNING_MISSION, "charged")
                return (0.0, 0.0, 0.0)
            if run.plan is None:
                run.plan = self._plan_to_node(node)
                if run.plan is None:
                    run.charging_detour.clear()
                    return (0.0, 0.0, 0.0)
            v, done = self._follow(run.plan, peers)
            if done:
                run.plan = None
                self.charging = True
                self._set_state(AgvState.CHARGING, f"charging at {node}")
            return v
        step = run.program.steps[run.step]
        if step.type in (StepType.GO_TO, StepType.DOCK):
            if run.plan is None:
                run.plan = self._plan_to_node(step.target)
                if run.plan is None:
                    run.state = MissionRunState.FAILED
                    self._event("mission", f"no path to {step.target}")
                    self._set_state(AgvState.IDLE, "mission failed")
                    return (0.0, 0.0, 0.0)
            v, done = self._follow(run.plan, peers)
            if done:
                if step.loaded_after is not None:
                    self.loaded = step.loaded_after
                self._next_step(now)
            return v
        if step.type is StepType.WAIT_S:
            run.state = MissionRunState.WAITING
            if now - run.step_started >= step.value:
                self._next_step(now)
            return (0.0, 0.0, 0.0)
        if step.type is StepType.WAIT_FOR_SIGNAL:
            run.state = MissionRunState.WAITING
            if step.target in self.signals:
                self.signals.discard(step.target)
                self._next_step(now)
            return (0.0, 0.0, 0.0)
        if step.type is StepType.CHARGE_UNTIL_PCT:
            here = self.graph.node(self.current_node) if self.graph else None
            if here is None or here.type not in (NodeType.CHARGER, NodeType.DOCK):
                self._next_step(now)  # not at a charger: skip
                return (0.0, 0.0, 0.0)
            if self.battery_pct >= step.value:
                self.charging = False
                self._set_state(AgvState.RUNNING_MISSION, "charge target reached")
                self._next_step(now)
            else:
                self.charging = True
                self._set_state(AgvState.CHARGING, f"charging at {here.id}")
            return (0.0, 0.0, 0.0)
        if step.type is StepType.LOOP:
            run.loops_done += 1
            if step.value == 0 or run.loops_done < step.value:
                run.step = 0
                run.step_started = now
                run.plan = None
                self._check_rules(run)
            else:
                run.state = MissionRunState.DONE
                self.run = None
                self._set_state(AgvState.IDLE, "mission complete")
        return (0.0, 0.0, 0.0)

    def _next_step(self, now: float) -> None:
        run = self.run
        assert run is not None
        run.step += 1
        run.step_started = now
        run.plan = None
        run.state = MissionRunState.RUNNING
        self._event(
            "mission",
            f"{run.program.mission_id} step {run.step}/{len(run.program.steps)}",
            mission_id=run.program.mission_id,
            step=run.step,
        )
        if run.step >= len(run.program.steps):
            run.state = MissionRunState.DONE
            self.run = None
            self._set_state(AgvState.IDLE, "mission complete")
            return
        self._check_rules(run)

    def _check_rules(self, run: _MissionRun) -> None:
        for rule in run.program.rules:
            if self.battery_pct < rule.value and not run.charging_detour and self.graph is not None:
                target = rule.target or self._nearest_charger()
                if target:
                    run.charging_detour.append((target, rule.resume_above_pct))
                    self._event(
                        "mission",
                        f"battery {self.battery_pct:.0f}% < {rule.value:.0f}%: charging at {target}",
                    )

    def _nearest_charger(self) -> str:
        if self.graph is None:
            return ""
        chargers = [n for n in self.graph.nodes if n.type in (NodeType.CHARGER, NodeType.DOCK)]
        if not chargers:
            return ""
        return min(chargers, key=lambda n: math.hypot(n.x - self.x, n.y - self.y)).id

    # ------------------------------------------------------------ outputs

    def link(self) -> LinkInfo:
        return LinkInfo(
            type=LinkType.WIFI, rssi_dbm=-55.0 - (self.agv_id % 5) * 3, ip=f"10.0.0.{100 + self.agv_id}"
        )

    def info(self) -> AgvInfo:
        return AgvInfo(
            agv_id=self.agv_id,
            stamp=self._now,
            name=self.name,
            sw_version=SW_VERSION,
            fw_version="sim",
            capabilities=["swerve", "teleop", "missions"],
            cameras=["front", "rear"],
            link=self.link(),
            simulated=True,
        )

    def _journal_track(self, now: float) -> None:
        speed = math.hypot(self.v[0], self.v[1])
        if self.journal is None or not self._track.due(now, self.state, speed):
            return
        run = self.run
        self.journal.append(
            now,
            track=TrackSample(
                x=self.x,
                y=self.y,
                theta=self.theta,
                state=self.state,
                speed_m_s=speed,
                battery_pct=self.battery_pct,
                map_id=self.active_map_id,
                mission_id=run.program.mission_id if run is not None else "",
                step=run.step if run is not None else 0,
            ),
        )

    def live_map(self) -> LiveMapMsg | None:
        """The SLAM map so far, or None when not mapping."""
        if self._live_map is None:
            return None
        self._live_map.reveal(self.x, self.y)
        return self._live_map.message(self.agv_id, self._now)

    def status(self) -> AgvStatus:
        run = self.run
        mission = MissionProgress()
        if run is not None:
            mission = MissionProgress(
                mission_id=run.program.mission_id,
                step=run.step,
                step_count=len(run.program.steps),
                state=run.state,
            )
        voltage = self.p.pack_voltage_empty_v + (self.p.pack_voltage_full_v - self.p.pack_voltage_empty_v) * (
            self.battery_pct / 100.0
        )
        speed = math.hypot(self.v[0], self.v[1])
        current = -8.0 if self.charging else 0.8 + 4.0 * speed
        # Same meaning as the Arduino's fault bits (docs/serial_protocol.md section 3).
        fault_bits = encode_fault_codes(list(self.alarms))
        return AgvStatus(
            agv_id=self.agv_id,
            stamp=self._now,
            state=self.state,
            pose=Pose2D(x=self.x, y=self.y, theta=self.theta),
            velocity=Velocity2D(vx=self.v[0], vy=self.v[1], wz=self.v[2]),
            battery=Battery(
                pct=round(self.battery_pct, 2),
                voltage_v=round(voltage, 3),
                current_a=current,
                charging=self.charging,
            ),
            motion_enabled=self.motion_enabled,
            estop_latched=self.estop_latched,
            speed_limit_m_s=self.speed_limit,
            map_id=self.active_map_id or (self.graph.map_id if self.graph else ""),
            mapping=self.mapping,
            route_graph_version=self.graph.version if self.graph else 0,
            mission=mission,
            current_node=self.current_node,
            current_lane=self.current_lane,
            loaded=self.loaded,
            localization_score=0.0 if FaultKind.LIDAR in self.faults else 0.95,
            fault_bits=fault_bits,
            active_alarms=len(self.alarms),
            control_session=self.control_session,
            link=self.link(),
            steering_rad=list(self.steering),
        )

    def path(self) -> PathMsg:
        plan = self.goto or (self.run.plan if self.run else None)
        poses = [Pose2D(x=self.x, y=self.y, theta=self.theta)]
        if plan is not None:
            poses += [Pose2D(x=p.x, y=p.y) for p in plan.points[plan.index :]]
        return PathMsg(agv_id=self.agv_id, stamp=self._now, poses=poses[:200])

    def _obstacles(self, peers: list[tuple[float, float]]) -> list[tuple[float, float, float]]:
        return [(px, py, self.p.footprint_radius_m) for px, py in peers]

    def scan(self, peers: list[tuple[float, float]]) -> ScanMsg | None:
        if FaultKind.LIDAR in self.faults:
            return None
        n = self.p.scan_points
        inc = 2.0 * math.pi / n
        obstacles = self._obstacles(peers)
        ranges = [
            to_mm(
                cast(
                    self.x,
                    self.y,
                    self.theta - math.pi + i * inc,
                    self.room,
                    obstacles,
                    self.p.lidar_max_range_m,
                )
            )
            for i in range(n)
        ]
        return ScanMsg(
            agv_id=self.agv_id,
            stamp=self._now,
            angle_min=-math.pi,
            angle_increment=inc,
            ranges_mm=ranges,
            pose=Pose2D(x=self.x, y=self.y, theta=self.theta),
        )

    def sonar(self, peers: list[tuple[float, float]]) -> SonarMsg | None:
        if FaultKind.ARDUINO in self.faults:
            return None
        obstacles = self._obstacles(peers)
        ranges = [
            to_mm(cast(self.x, self.y, self.theta + a, self.room, obstacles, self.p.sonar_max_range_m))
            for a in self.p.sonar_angles_rad[:8]
        ]
        return SonarMsg(agv_id=self.agv_id, stamp=self._now, ranges_mm=ranges)

    def health(self) -> HealthReport:
        def chk(name: str, bad: bool, msg_bad: str, value: float | None = None) -> HealthCheck:
            return HealthCheck(
                name=name,
                level=HealthLevel.ERROR if bad else HealthLevel.OK,
                message=msg_bad if bad else "ok",
                value=value,
            )

        low = self.battery_pct < self.p.battery_low_pct
        checks = [
            chk("arduino_link", FaultKind.ARDUINO in self.faults, "no packets from Arduino", 50.0),
            chk("lidar", FaultKind.LIDAR in self.faults, "no scans", 10.0),
            chk("hub_motors", FaultKind.MOTOR in self.faults, "motor fault reported"),
            chk("estop_chain", FaultKind.ESTOP_BUTTON in self.faults, "E-stop pressed"),
            chk("bumpers", FaultKind.BUMPER in self.faults, "bumper pressed"),
            HealthCheck(
                name="battery",
                level=HealthLevel.WARN if low else HealthLevel.OK,
                message=f"{self.battery_pct:.0f}%",
                value=self.battery_pct,
            ),
            HealthCheck(name="hailo", level=HealthLevel.OK, message="simulated", value=None),
            HealthCheck(name="camera_front", level=HealthLevel.OK, message="simulated", value=15.0),
            HealthCheck(name="camera_rear", level=HealthLevel.OK, message="simulated", value=15.0),
        ]
        return HealthReport(
            agv_id=self.agv_id,
            stamp=self._now,
            checks=checks,
            cpu_pct=22.0 + self.agv_id % 7,
            cpu_temp_c=52.0,
            mem_pct=38.0,
            disk_pct=41.0,
            uptime_s=self._now - self.boot_time,
        )

    def active_alarm_msgs(self) -> list[AlarmMsg]:
        return list(self.alarms.values())

    def drain_outbox(self) -> list[Envelope]:
        out = list(self.outbox)
        self.outbox.clear()
        return out

    def query_logs(
        self, since: float, until: float | None, min_level: LogLevel, limit: int
    ) -> list[LogRecord]:
        order = list(LogLevel)
        floor = order.index(min_level)
        hits = [
            r
            for r in self.logs
            if r.stamp >= since and (until is None or r.stamp <= until) and order.index(r.level) >= floor
        ]
        return hits[:limit]
