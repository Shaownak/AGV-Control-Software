"""What behaviour tree nodes see each tick: the robot (actions + snapshot), traffic, the planner and a blackboard."""

from __future__ import annotations

import enum
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from .params import RouteParams
from .path import PathPose
from .planner import Route, RoutePlanner
from .traffic import TrafficPort


class NavStatus(enum.Enum):
    NONE = "none"
    ACTIVE = "active"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RoutePort(Protocol):
    """Robot actions used by route following (the agent's RobotPort provides them)."""

    def follow_path(self, poses: list[PathPose], heading: bool = True) -> tuple[bool, str]:
        """Drive along the poses; `heading` = the final orientation must be reached (else position only)."""
        ...
    def cancel_navigation(self) -> None: ...
    def set_speed_limit(self, speed_m_s: float) -> None: ...
    def dock(self, x: float, y: float, yaw: float) -> tuple[bool, str]:
        """Final docking on the marker from the staging pose (Nav2 docking server); progress in `dock`."""
        ...
    def undock(self) -> tuple[bool, str]: ...
    def cancel_docking(self) -> None: ...


@dataclass
class RobotSnapshot:
    pose: tuple[float, float, float] = (0.0, 0.0, 0.0)
    battery_pct: float = 0.0
    charging: bool = False
    nav: NavStatus = NavStatus.NONE
    nav_message: str = ""
    dock: NavStatus = NavStatus.NONE  # docking / undocking action
    dock_message: str = ""


@dataclass
class Board:
    """Blackboard shared by the nodes of one mission run."""

    route: Route | None = None
    blocked_until: dict[str, float] = field(default_factory=dict)  # lane id -> time it may be used again
    failed_lane: str = ""  # lane that made the last FollowRoute fail (Reroute avoids it)
    failed_toward: str = ""  # node of failed_lane the blockage lies toward ("" = unknown / whole lane)
    blocked_toward: dict[str, str] = field(default_factory=dict)  # blocked lane -> node the blockage lies toward
    failure: str = ""  # reason of the last failure
    lane_id: str = ""  # lane the AGV is on (FollowPeer / Overtake inputs)
    next_lane_id: str = ""
    leg_index: int = 0
    s_m: float = 0.0
    follow_limit_m_s: float | None = None  # from FollowPeer
    offsets: dict[int, float] = field(default_factory=dict)  # leg index -> lateral offset m (Overtake)
    route_zones: frozenset[str] = frozenset()  # zones the active route still needs (not released)
    path: list[PathPose] = field(default_factory=list)  # path sent to the controller (status display)
    charging: bool = False
    waiting: str = ""  # what the run is waiting for ("" = not waiting)
    claim: str = ""  # charger / dock node reserved for this run (lock `dock:<id>`)
    failure_alarm: str = ""  # alarm code that explains a failed run (e.g. DOCK-FAILED)

    def blocked(self, now: float) -> frozenset[str]:
        return frozenset(lane for lane, until in self.blocked_until.items() if until > now)


@dataclass
class Context:
    now: float
    robot: RoutePort
    state: RobotSnapshot
    traffic: TrafficPort
    planner: RoutePlanner
    params: RouteParams
    board: Board
    max_speed_m_s: float  # the AGV's configured limit (route speeds never exceed it)
    signals: set[str] = field(default_factory=set)
    emit: Callable[[str], None] = lambda _msg: None
    alarms: set[str] = field(default_factory=set)  # alarm codes wanted this tick (filled by nodes)
    set_loaded: Callable[[bool], None] = lambda _v: None
    docked: str = ""  # charger / dock node the AGV stands docked at ("" = none); kept by the agent across runs
    hold: str = ""  # a detection rule holds the AGV (reason); motion waits until it is "" again
    set_docked: Callable[[str], None] = lambda _v: None

    def node_at(self, node_id: str) -> bool:
        n = self.planner.nodes.get(node_id)
        if n is None:
            return False
        x, y, _ = self.state.pose
        return math.hypot(n.x - x, n.y - y) <= self.params.arrive_tolerance_m
