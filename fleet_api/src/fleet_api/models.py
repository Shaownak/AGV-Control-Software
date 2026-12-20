"""Fleet API message schemas (v1). Source of truth for docs/fleet_api.md §5."""

from __future__ import annotations

import time
import uuid
from enum import StrEnum
from typing import Annotated, Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from .version import SCHEMA_VERSION

AgvId = Annotated[int, Field(ge=1, le=999)]
Percent = Annotated[float, Field(ge=0.0, le=100.0)]
NonNegFloat = Annotated[float, Field(ge=0.0)]


def _now() -> float:
    return time.time()


def _uuid() -> str:
    return uuid.uuid4().hex


LIVE_MAP_MAX_SIDE_PX = 8000  # as maps.MAX_SIDE_PX
LIVE_MAP_MAX_BYTES = 8 * 1024 * 1024


class FleetModel(BaseModel):
    """Base for all fleet API structures: ignore unknown fields (forward compatible)."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class Envelope(FleetModel):
    """Every top-level message carries the schema version and a sender timestamp."""

    v: int = SCHEMA_VERSION
    stamp: float = Field(default_factory=_now)


class AgvMessage(Envelope):
    agv_id: AgvId


# ---------------------------------------------------------------- enums


class AgvState(StrEnum):
    BOOTING = "BOOTING"
    HOMING = "HOMING"
    IDLE = "IDLE"
    RUNNING_MISSION = "RUNNING_MISSION"
    MANUAL = "MANUAL"
    PAUSED = "PAUSED"
    CHARGING = "CHARGING"
    ESTOP = "ESTOP"
    FAULT = "FAULT"
    OFFLINE = "OFFLINE"  # assigned by observers only


class LinkType(StrEnum):
    WIRED = "wired"
    WIFI = "wifi"
    UNKNOWN = "unknown"


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class HealthLevel(StrEnum):
    OK = "ok"
    WARN = "warn"
    ERROR = "error"
    STALE = "stale"


class LogLevel(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class Role(StrEnum):
    OPERATOR = "operator"
    ENGINEER = "engineer"
    ADMIN = "admin"

    @property
    def rank(self) -> int:
        return _ROLE_RANK[self]

    def allows(self, required: Role) -> bool:
        return self.rank >= required.rank


_ROLE_RANK = {Role.OPERATOR: 0, Role.ENGINEER: 1, Role.ADMIN: 2}


class CommandName(StrEnum):
    PING = "ping"
    ENABLE_MOTION = "enable_motion"
    DISABLE_MOTION = "disable_motion"
    PAUSE = "pause"
    RESUME = "resume"
    SOFT_ESTOP = "soft_estop"
    RELEASE_ESTOP = "release_estop"
    CLEAR_FAULTS = "clear_faults"
    SET_SPEED_LIMIT = "set_speed_limit"
    GOTO_NODE = "goto_node"
    GOTO_POSE = "goto_pose"
    START_MISSION = "start_mission"
    CANCEL_MISSION = "cancel_mission"
    SIGNAL = "signal"
    SET_LOADED = "set_loaded"
    ACQUIRE_CONTROL = "acquire_control"
    RELEASE_CONTROL = "release_control"
    START_MAPPING = "start_mapping"
    STOP_MAPPING = "stop_mapping"
    HOME_STEERING = "home_steering"
    SELF_TEST = "self_test"
    REBOOT = "reboot"
    CALIBRATE = "calibrate"  # calibration wizards (P3.6, docs/tuning.md)


COMMAND_MIN_ROLE: dict[CommandName, Role] = {
    CommandName.PING: Role.OPERATOR,
    CommandName.ENABLE_MOTION: Role.OPERATOR,
    CommandName.DISABLE_MOTION: Role.OPERATOR,
    CommandName.PAUSE: Role.OPERATOR,
    CommandName.RESUME: Role.OPERATOR,
    CommandName.SOFT_ESTOP: Role.OPERATOR,
    CommandName.RELEASE_ESTOP: Role.ENGINEER,
    CommandName.CLEAR_FAULTS: Role.ENGINEER,
    CommandName.SET_SPEED_LIMIT: Role.OPERATOR,
    CommandName.GOTO_NODE: Role.OPERATOR,
    CommandName.GOTO_POSE: Role.OPERATOR,
    CommandName.START_MISSION: Role.OPERATOR,
    CommandName.CANCEL_MISSION: Role.OPERATOR,
    CommandName.SIGNAL: Role.OPERATOR,
    CommandName.SET_LOADED: Role.OPERATOR,
    CommandName.ACQUIRE_CONTROL: Role.OPERATOR,
    CommandName.RELEASE_CONTROL: Role.OPERATOR,
    CommandName.START_MAPPING: Role.ENGINEER,
    CommandName.STOP_MAPPING: Role.ENGINEER,
    CommandName.HOME_STEERING: Role.ENGINEER,
    CommandName.SELF_TEST: Role.ENGINEER,
    CommandName.REBOOT: Role.ADMIN,
    CommandName.CALIBRATE: Role.ENGINEER,
}


class ConfigKind(StrEnum):
    MAP = "map"
    ROUTE_GRAPH = "route_graph"
    MISSION = "mission"
    PARAMS = "params"
    DETECTION_RULES = "detection_rules"
    ROSTER = "roster"


class ConfigOp(StrEnum):
    GET = "get"
    PUT = "put"
    LIST = "list"
    ACTIVATE = "activate"


class VideoAction(StrEnum):
    START = "start"
    KEEPALIVE = "keepalive"
    STOP = "stop"


class MissionRunState(StrEnum):
    NONE = "none"
    RUNNING = "running"
    PAUSED = "paused"
    WAITING = "waiting"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


# ---------------------------------------------------------------- building blocks


class Pose2D(FleetModel):
    x: float = 0.0
    y: float = 0.0
    theta: float = 0.0


class Velocity2D(FleetModel):
    vx: float = 0.0
    vy: float = 0.0
    wz: float = 0.0


class Battery(FleetModel):
    pct: Percent = 0.0
    voltage_v: NonNegFloat = 0.0
    current_a: float = 0.0
    charging: bool = False


class LinkInfo(FleetModel):
    type: LinkType = LinkType.UNKNOWN
    rssi_dbm: float | None = None
    ip: str = ""


class MissionProgress(FleetModel):
    mission_id: str = ""
    step: int = Field(default=0, ge=0)
    step_count: int = Field(default=0, ge=0)
    state: MissionRunState = MissionRunState.NONE


class HealthCheck(FleetModel):
    name: str
    level: HealthLevel
    message: str = ""
    value: float | None = None


class Detection(FleetModel):
    class_name: str
    score: float = Field(ge=0.0, le=1.0)
    x: float
    y: float
    w: float = Field(ge=0.0)
    h: float = Field(ge=0.0)
    range_m: float | None = None


class LogRecord(FleetModel):
    stamp: float
    level: LogLevel
    source: str
    message: str


# ---------------------------------------------------------------- AGV -> PC


class AgvInfo(AgvMessage):
    TOPIC: ClassVar[str] = "info"
    name: str
    model: str = "fcs-swerve-600"
    sw_version: str = ""
    fw_version: str = ""
    capabilities: list[str] = Field(default_factory=list)
    cameras: list[str] = Field(default_factory=list)
    link: LinkInfo = Field(default_factory=LinkInfo)
    simulated: bool = False


class AutoMap(StrEnum):
    OFF = "off"
    STARTING = "starting"  # mapping and navigation software starting
    RUNNING = "running"  # the AGV drives by itself
    DONE = "done"  # nothing reachable is left to explore; the map is not saved yet
    STOPPED = "stopped"  # ended early; never goes on by itself


class AgvStatus(AgvMessage):
    TOPIC: ClassVar[str] = "status"
    state: AgvState
    pose: Pose2D = Field(default_factory=Pose2D)
    velocity: Velocity2D = Field(default_factory=Velocity2D)
    battery: Battery = Field(default_factory=Battery)
    motion_enabled: bool = False
    estop_latched: bool = False
    speed_limit_m_s: NonNegFloat = 0.0
    map_id: str = ""
    mapping: bool = False  # SLAM is running; its map is published on `live_map`
    auto_map: AutoMap = AutoMap.OFF  # auto mapping: the AGV explores by itself (start_mapping {auto: true})
    auto_map_note: str = Field(default="", max_length=300)  # what it is doing, or why it stopped
    route_graph_version: int = 0
    mission: MissionProgress = Field(default_factory=MissionProgress)
    current_node: str = ""
    current_lane: str = ""
    loaded: bool = False
    localization_score: float = Field(default=0.0, ge=0.0, le=1.0)
    fault_bits: int = Field(default=0, ge=0)
    active_alarms: int = Field(default=0, ge=0)
    control_session: str = ""
    link: LinkInfo = Field(default_factory=LinkInfo)
    steering_rad: list[float] = Field(default_factory=lambda: [0.0, 0.0], min_length=2, max_length=2)


class PathMsg(AgvMessage):
    TOPIC: ClassVar[str] = "path"
    poses: list[Pose2D] = Field(default_factory=list, max_length=200)


class ScanMsg(AgvMessage):
    TOPIC: ClassVar[str] = "scan"
    angle_min: float
    angle_increment: float = Field(gt=0.0)
    ranges_mm: list[Annotated[int, Field(ge=0, le=65535)]] = Field(max_length=360)
    pose: Pose2D = Field(default_factory=Pose2D)


class LiveMapMsg(AgvMessage):
    """The SLAM map so far, sent on every SLAM map update while mapping. Image as in MapDoc."""

    TOPIC: ClassVar[str] = "live_map"
    resolution_m: float = Field(gt=0.0, le=1.0)
    origin: Pose2D = Field(default_factory=Pose2D)
    width: int = Field(gt=0, le=LIVE_MAP_MAX_SIDE_PX)
    height: int = Field(gt=0, le=LIVE_MAP_MAX_SIDE_PX)
    image_png: bytes = Field(max_length=LIVE_MAP_MAX_BYTES)


class SonarMsg(AgvMessage):
    TOPIC: ClassVar[str] = "sonar"
    ranges_mm: list[Annotated[int, Field(ge=0, le=65535)]] = Field(min_length=8, max_length=8)


class HealthReport(AgvMessage):
    TOPIC: ClassVar[str] = "health"
    checks: list[HealthCheck] = Field(default_factory=list)
    cpu_pct: Percent = 0.0
    cpu_temp_c: float = 0.0
    mem_pct: Percent = 0.0
    disk_pct: Percent = 0.0
    uptime_s: NonNegFloat = 0.0


class AlarmMsg(AgvMessage):
    TOPIC: ClassVar[str] = "alarm"
    code: str
    severity: Severity
    message: str
    suggested_fix: str = ""
    active: bool = True


class EventMsg(AgvMessage):
    TOPIC: ClassVar[str] = "event"
    kind: str
    message: str = ""
    user: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class DetectionsMsg(AgvMessage):
    TOPIC: ClassVar[str] = "detections"
    camera: str
    image_width: int = Field(gt=0)
    image_height: int = Field(gt=0)
    detections: list[Detection] = Field(default_factory=list)


class LogMsg(AgvMessage):
    TOPIC: ClassVar[str] = "log"
    record: LogRecord


# ---------------------------------------------------------------- PC -> AGV


class TeleopMsg(Envelope):
    TOPIC: ClassVar[str] = "teleop"
    session_id: str = Field(min_length=1)
    seq: int = Field(ge=0)
    vx: float = 0.0
    vy: float = 0.0
    wz: float = 0.0
    deadman: bool = False


class StopAllMsg(Envelope):
    user: str
    reason: str = ""
    request_id: str = Field(default_factory=_uuid)


class PcHeartbeat(Envelope):
    backend_version: str = ""
    instance_id: str = (
        ""  # new random id every backend start: AGVs drop manual control granted by a gone instance
    )
    apps: int | None = Field(default=None, ge=0)  # open Fleet Control Station apps; None = not reported


class CommandRequest(Envelope):
    command: CommandName
    params: dict[str, Any] = Field(default_factory=dict)
    request_id: str = Field(default_factory=_uuid)
    user: str
    role: Role


class CommandReply(AgvMessage):
    request_id: str
    ok: bool
    message: str = ""
    state: AgvState | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class ConfigRequest(Envelope):
    op: ConfigOp
    kind: ConfigKind
    doc_id: str = ""
    version: int = Field(default=0, ge=0)
    force: bool = False
    body: dict[str, Any] | bytes | None = None
    request_id: str = Field(default_factory=_uuid)
    user: str = ""
    role: Role = Role.OPERATOR


class ConfigItem(FleetModel):
    doc_id: str
    version: int
    checksum: str = ""
    active: bool = False


class ConfigReply(AgvMessage):
    request_id: str
    ok: bool
    message: str = ""
    doc_id: str = ""
    version: int = 0
    checksum: str = ""
    body: dict[str, Any] | bytes | None = None
    items: list[ConfigItem] = Field(default_factory=list)


class LogQuery(Envelope):
    since: float = 0.0
    until: float | None = None
    min_level: LogLevel = LogLevel.INFO
    max_records: int = Field(default=1000, ge=1, le=10000)
    request_id: str = Field(default_factory=_uuid)


class LogChunk(AgvMessage):
    request_id: str
    records: list[LogRecord] = Field(default_factory=list)
    more: bool = False


# ---------------------------------------------------------------- journal (log upload and sync, P4.2)


class JournalKind(StrEnum):
    EVENT = "event"
    LOG = "log"
    TRACK = "track"


class JournalEvent(FleetModel):
    """An EventMsg as journaled (its stamp is the record's stamp)."""

    kind: str
    message: str = ""
    user: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class TrackSample(FleetModel):
    """Where the AGV was and what it did: recorded on the AGV for replay, also while the PC is off."""

    x: float = 0.0
    y: float = 0.0
    theta: float = 0.0
    state: AgvState = AgvState.IDLE
    speed_m_s: NonNegFloat = 0.0
    battery_pct: float = 0.0
    map_id: str = ""
    mission_id: str = ""
    step: int = 0


class JournalRecord(FleetModel):
    """One journal entry; exactly the field matching `kind` is set. `seq` increases by 1 per record."""

    seq: int = Field(ge=1)
    stamp: float
    kind: JournalKind
    event: JournalEvent | None = None
    log: LogRecord | None = None
    track: TrackSample | None = None


class JournalQuery(Envelope):
    """Records with seq > after_seq, oldest first (log upload and sync after reconnect)."""

    after_seq: int = Field(default=0, ge=0)
    max_records: int = Field(default=2000, ge=1, le=5000)
    kinds: list[JournalKind] = Field(default_factory=lambda: list(JournalKind))
    request_id: str = Field(default_factory=_uuid)


class JournalChunk(AgvMessage):
    """`journal_id` changes when the AGV's journal is recreated (seq restarts at 1). `first_seq` is the
    oldest record still stored (older ones were rotated out), `last_seq` the newest; `more` = records after
    this chunk."""

    request_id: str
    journal_id: str
    first_seq: int = 0
    last_seq: int = 0
    records: list[JournalRecord] = Field(default_factory=list)
    more: bool = False


class VideoRequest(Envelope):
    camera: str
    action: VideoAction
    request_id: str = Field(default_factory=_uuid)


class VideoReply(AgvMessage):
    request_id: str
    ok: bool
    whep_url: str = ""
    message: str = ""


# Models published per AGV topic, for decoding by key.
TOPIC_MODELS: dict[str, type[Envelope]] = {
    "info": AgvInfo,
    "status": AgvStatus,
    "path": PathMsg,
    "scan": ScanMsg,
    "live_map": LiveMapMsg,
    "sonar": SonarMsg,
    "health": HealthReport,
    "alarm": AlarmMsg,
    "event": EventMsg,
    "detections": DetectionsMsg,
    "log": LogMsg,
    "teleop": TeleopMsg,
}
