"""Route graph and mission program documents with validation.

Specs: docs/route_graph_format.md and docs/mission_format.md.
"""

from __future__ import annotations

import math
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import Field, field_validator, model_validator

from .checksum import compute_checksum, verify_checksum
from .limits import DEFAULT_MAX_SPEED_M_S
from .models import FleetModel

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_\-]{1,32}$")]

ROUTE_GRAPH_FORMAT: Literal["fcs.route_graph"] = "fcs.route_graph"
MISSION_FORMAT: Literal["fcs.mission"] = "fcs.mission"
SUPPORTED_FORMAT_VERSION: Literal[1] = 1

LANE_WIDTH_MIN_M = 0.6
LANE_WIDTH_MAX_M = 10.0
LANE_SPEED_MIN_M_S = 0.05
WARN_LANE_LENGTH_M = 50.0
WARN_LANE_WIDTH_M = 1.0
TWO_WAY_SIDE_BY_SIDE_M = (
    3.6  # narrower two-way lanes cannot hold two AGVs side by side (agv_traffic passing width)
)
INTERSECTION_MIN_LANES = 3
MAX_WAIT_S = 86_400.0


def normalize_angle(angle: float) -> float:
    """Wrap an angle into (-pi, pi]."""
    wrapped = math.remainder(angle, 2.0 * math.pi)
    return math.pi if wrapped == -math.pi else wrapped


@dataclass
class ValidationResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


# ---------------------------------------------------------------- route graph


class NodeType(StrEnum):
    WAYPOINT = "waypoint"
    STATION = "station"
    CHARGER = "charger"
    DOCK = "dock"


class LaneDirection(StrEnum):
    ONE_WAY = "one_way"
    TWO_WAY = "two_way"


class RouteNode(FleetModel):
    id: Identifier
    x: float = Field(allow_inf_nan=False)
    y: float = Field(allow_inf_nan=False)
    type: NodeType = NodeType.WAYPOINT
    heading: float | None = Field(default=None, allow_inf_nan=False)

    @field_validator("heading")
    @classmethod
    def _normalise_heading(cls, value: float | None) -> float | None:
        return None if value is None else normalize_angle(value)


class RouteLane(FleetModel):
    id: Identifier
    from_node: Identifier = Field(alias="from")
    to_node: Identifier = Field(alias="to")
    width_m: float = Field(ge=LANE_WIDTH_MIN_M, le=LANE_WIDTH_MAX_M)
    direction: LaneDirection = LaneDirection.TWO_WAY
    passing_allowed: bool = False
    speed_limit: float = Field(ge=LANE_SPEED_MIN_M_S, le=DEFAULT_MAX_SPEED_M_S)
    lock_zone_id: Identifier | None = None

    @model_validator(mode="after")
    def _no_self_loop(self) -> Self:
        if self.from_node == self.to_node:
            raise ValueError(f"lane {self.id}: from and to are the same node")
        return self


class RouteGraph(FleetModel):
    format: Literal["fcs.route_graph"] = ROUTE_GRAPH_FORMAT
    format_version: Literal[1] = SUPPORTED_FORMAT_VERSION
    graph_id: Identifier
    version: int = Field(ge=0)
    map_id: str = ""
    checksum: str = ""
    nodes: list[RouteNode] = Field(default_factory=list)
    lanes: list[RouteLane] = Field(default_factory=list)

    def to_doc(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)

    def with_checksum(self) -> RouteGraph:
        return self.model_copy(update={"checksum": compute_checksum(self.to_doc())})

    def checksum_ok(self) -> bool:
        return verify_checksum(self.to_doc())

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.to_doc(), sort_keys=False)

    @classmethod
    def from_yaml(cls, text: str) -> RouteGraph:
        return cls.model_validate(yaml.safe_load(text))

    def node(self, node_id: str) -> RouteNode | None:
        return next((n for n in self.nodes if n.id == node_id), None)

    def adjacency(self) -> dict[str, list[tuple[str, RouteLane]]]:
        """Directed adjacency: node -> [(neighbour, lane)]."""
        adj: dict[str, list[tuple[str, RouteLane]]] = defaultdict(list)
        for lane in self.lanes:
            adj[lane.from_node].append((lane.to_node, lane))
            if lane.direction is LaneDirection.TWO_WAY:
                adj[lane.to_node].append((lane.from_node, lane))
        return adj

    def reachable_from(self, start: str) -> set[str]:
        adj = self.adjacency()
        seen = {start}
        queue = deque([start])
        while queue:
            for nxt, _ in adj.get(queue.popleft(), []):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        return seen

    def lane_length_m(self, lane: RouteLane) -> float:
        a, b = self.node(lane.from_node), self.node(lane.to_node)
        if a is None or b is None:
            return math.nan
        return math.hypot(b.x - a.x, b.y - a.y)

    def validate_graph(self) -> ValidationResult:
        """Rules 2-4 and 6 of route_graph_format.md §2 (rule 5 needs the map, done in the backend)."""
        res = ValidationResult()
        node_ids = [n.id for n in self.nodes]
        lane_ids = [lane.id for lane in self.lanes]
        for kind, ids in (("node", node_ids), ("lane", lane_ids)):
            dupes = sorted({i for i in ids if ids.count(i) > 1})
            if dupes:
                res.errors.append(f"duplicate {kind} ids: {', '.join(dupes)}")
        known = set(node_ids)
        directed_pairs: set[tuple[str, str]] = set()
        incoming: dict[str, int] = defaultdict(int)
        for lane in self.lanes:
            for end in (lane.from_node, lane.to_node):
                if end not in known:
                    res.errors.append(f"lane {lane.id}: unknown node {end}")
            pairs = [(lane.from_node, lane.to_node)]
            if lane.direction is LaneDirection.TWO_WAY:
                pairs.append((lane.to_node, lane.from_node))
            for pair in pairs:
                if pair in directed_pairs:
                    res.errors.append(f"lane {lane.id}: duplicate connection {pair[0]} -> {pair[1]}")
                directed_pairs.add(pair)
                incoming[pair[1]] += 1
        if res.errors:
            return res

        special = [n.id for n in self.nodes if n.type is not NodeType.WAYPOINT]
        for src in special:
            unreachable = sorted(set(special) - self.reachable_from(src))
            if unreachable:
                res.errors.append(f"from {src} these nodes are unreachable: {', '.join(unreachable)}")
        for n in self.nodes:
            if n.type is NodeType.DOCK:
                if n.heading is None:
                    res.errors.append(f"dock {n.id} needs a heading")
                if incoming[n.id] != 1:
                    res.errors.append(
                        f"dock {n.id} must have exactly one incoming lane (has {incoming[n.id]})"
                    )

        degree: dict[str, int] = defaultdict(int)
        zoned: dict[str, bool] = defaultdict(bool)
        for lane in self.lanes:
            length = self.lane_length_m(lane)
            if length > WARN_LANE_LENGTH_M:
                res.warnings.append(f"lane {lane.id} is {length:.1f} m long")
            if lane.width_m < WARN_LANE_WIDTH_M:
                res.warnings.append(f"lane {lane.id} is only {lane.width_m:.2f} m wide")
            if (
                lane.direction is LaneDirection.TWO_WAY
                and lane.width_m < TWO_WAY_SIDE_BY_SIDE_M
                and lane.lock_zone_id is None
            ):
                res.warnings.append(
                    f"two-way lane {lane.id} is narrower than {TWO_WAY_SIDE_BY_SIDE_M} m and has no "
                    "lock zone: AGVs driving opposite ways can meet head-on and block each other"
                )
            for end in (lane.from_node, lane.to_node):
                degree[end] += 1
                zoned[end] = zoned[end] or lane.lock_zone_id is not None
        for node_id, deg in sorted(degree.items()):
            if deg >= INTERSECTION_MIN_LANES and not zoned[node_id]:
                res.warnings.append(f"intersection {node_id} ({deg} lanes) has no lock zone")
        return res


# ---------------------------------------------------------------- missions


class StepType(StrEnum):
    GO_TO = "go_to"
    WAIT_S = "wait_s"
    WAIT_FOR_SIGNAL = "wait_for_signal"
    DOCK = "dock"
    CHARGE_UNTIL_PCT = "charge_until_pct"
    LOOP = "loop"


class RuleType(StrEnum):
    CHARGE_BELOW_PCT = "charge_below_pct"


_STEPS_WITH_TARGET = {StepType.GO_TO, StepType.WAIT_FOR_SIGNAL, StepType.DOCK}


class MissionStep(FleetModel):
    type: StepType
    target: str = ""
    value: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    timeout_s: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    loaded_after: bool | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.type in _STEPS_WITH_TARGET and not self.target:
            raise ValueError(f"step {self.type.value} needs a target")
        if self.type is StepType.WAIT_S and self.value > MAX_WAIT_S:
            raise ValueError(f"wait_s value must be <= {MAX_WAIT_S}")
        if self.type is StepType.CHARGE_UNTIL_PCT and not 1.0 <= self.value <= 100.0:
            raise ValueError("charge_until_pct value must be 1..100")
        if self.type is StepType.LOOP and self.value != int(self.value):
            raise ValueError("loop count must be an integer")
        return self


class MissionRule(FleetModel):
    type: RuleType
    value: float = Field(gt=0.0, lt=100.0)
    target: str = ""
    resume_above_pct: float = Field(default=80.0, gt=0.0, le=100.0)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.resume_above_pct <= self.value:
            raise ValueError("resume_above_pct must be above the charge threshold")
        return self


class MissionProgram(FleetModel):
    format: Literal["fcs.mission"] = MISSION_FORMAT
    format_version: Literal[1] = SUPPORTED_FORMAT_VERSION
    mission_id: Identifier
    version: int = Field(ge=0)
    name: str = ""
    route_graph_id: str = ""
    checksum: str = ""
    steps: list[MissionStep] = Field(min_length=1)
    rules: list[MissionRule] = Field(default_factory=list)

    @model_validator(mode="after")
    def _loop_last(self) -> Self:
        for i, step in enumerate(self.steps):
            if step.type is StepType.LOOP and i != len(self.steps) - 1:
                raise ValueError("loop must be the last step")
        return self

    def to_doc(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)

    def with_checksum(self) -> MissionProgram:
        return self.model_copy(update={"checksum": compute_checksum(self.to_doc())})

    def checksum_ok(self) -> bool:
        return verify_checksum(self.to_doc())

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.to_doc(), sort_keys=False)

    @classmethod
    def from_yaml(cls, text: str) -> MissionProgram:
        return cls.model_validate(yaml.safe_load(text))

    def validate_against(self, graph: RouteGraph) -> ValidationResult:
        res = ValidationResult()
        if self.route_graph_id and self.route_graph_id != graph.graph_id:
            res.errors.append(f"mission refers to graph {self.route_graph_id}, got {graph.graph_id}")
            return res
        prev: str | None = None
        for i, step in enumerate(self.steps):
            if step.type not in (StepType.GO_TO, StepType.DOCK):
                continue
            node = graph.node(step.target)
            if node is None:
                res.errors.append(f"step {i}: unknown node {step.target}")
                continue
            if step.type is StepType.DOCK and node.type is not NodeType.DOCK:
                res.errors.append(f"step {i}: {step.target} is not a dock")
            if prev is not None and step.target not in graph.reachable_from(prev):
                res.errors.append(f"step {i}: {step.target} is not reachable from {prev}")
            prev = step.target
        for rule in self.rules:
            if rule.target:
                node = graph.node(rule.target)
                if node is None or node.type not in (NodeType.CHARGER, NodeType.DOCK):
                    res.errors.append(f"rule {rule.type.value}: {rule.target} is not a charger or dock")
        return res


# ---------------------------------------------------------------- site roster (traffic_protocol.md section 1)

ROSTER_FORMAT: Literal["fcs.roster"] = "fcs.roster"
ROSTER_DOC_ID = "site"
MAX_AGV_ID = 65535  # PeerState.agv_id is uint16


class Roster(FleetModel):
    """Active AGVs of the site: the quorum base of the zone-lock protocol. Published by the PC, stored on
    every AGV (config kind `roster`, doc id `site`). AGVs marked out of service are not active."""

    format: Literal["fcs.roster"] = ROSTER_FORMAT
    roster_version: int = Field(ge=1)
    agv_ids: list[int] = Field(min_length=1)
    out_of_service: list[int] = Field(default_factory=list)

    @field_validator("agv_ids", "out_of_service")
    @classmethod
    def _ids(cls, v: list[int]) -> list[int]:
        if any(not 1 <= i <= MAX_AGV_ID for i in v):
            raise ValueError(f"AGV ids must be 1..{MAX_AGV_ID}")
        if len(set(v)) != len(v):
            raise ValueError("duplicate AGV ids")
        return sorted(v)

    @property
    def active(self) -> frozenset[int]:
        return frozenset(self.agv_ids) - frozenset(self.out_of_service)

    def to_doc(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


# ---------------------------------------------------------------- detection rules (traffic_protocol.md §7)

DETECTION_RULES_FORMAT: Literal["fcs.detection_rules"] = "fcs.detection_rules"
DETECTION_RULES_DOC_ID = "site"
DETECTION_MAX_RANGE_M = 20.0


class DetectionZone(StrEnum):
    AHEAD = "ahead"
    BEHIND = "behind"
    LEFT = "left"
    RIGHT = "right"
    ANY = "any"


class DetectionAction(StrEnum):
    SLOW = "slow"
    STOP = "stop"
    ALARM = "alarm"


class DetectionRule(FleetModel):
    """One rule: when a `class_name` object is seen in `zone` closer than `within_m`, apply `action`.
    Rules only add restrictions (lower speed, hold, alarm), never relax another safety layer."""

    name: Identifier
    class_name: str = Field(min_length=1, max_length=64)  # detector class, e.g. person, forklift, truck
    zone: DetectionZone = DetectionZone.AHEAD
    within_m: float = Field(gt=0.0, le=DETECTION_MAX_RANGE_M)
    action: DetectionAction
    speed_m_s: float | None = Field(default=None, ge=LANE_SPEED_MIN_M_S, le=DEFAULT_MAX_SPEED_M_S)  # for slow
    min_score: float = Field(default=0.5, ge=0.05, le=1.0)
    hold_s: float = Field(default=1.0, ge=0.0, le=60.0)  # effect lasts this long after the last match

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.action is DetectionAction.SLOW and self.speed_m_s is None:
            raise ValueError(f"rule {self.name}: slow needs speed_m_s")
        if self.action is not DetectionAction.SLOW and self.speed_m_s is not None:
            raise ValueError(f"rule {self.name}: speed_m_s only applies to slow")
        return self


class DetectionRules(FleetModel):
    format: Literal["fcs.detection_rules"] = DETECTION_RULES_FORMAT
    version: int = Field(ge=1)
    rules: list[DetectionRule] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _unique(self) -> Self:
        names = [r.name for r in self.rules]
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            raise ValueError(f"duplicate rule names: {', '.join(dupes)}")
        return self

    def to_doc(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True)
