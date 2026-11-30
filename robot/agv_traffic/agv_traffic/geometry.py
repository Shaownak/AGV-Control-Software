"""Lane and zone geometry from the route graph: where along a lane a pose is, and whether it is inside a zone."""

from __future__ import annotations

import math
from dataclasses import dataclass

from fleet_api.formats import LaneDirection, RouteGraph


@dataclass(frozen=True)
class LaneGeom:
    lane_id: str
    x0: float
    y0: float
    x1: float
    y1: float
    width_m: float
    two_way: bool
    passing_allowed: bool
    speed_limit_m_s: float
    zone: str | None

    @property
    def length_m(self) -> float:
        return math.hypot(self.x1 - self.x0, self.y1 - self.y0)

    def frame(self, x: float, y: float) -> tuple[float, float]:
        """(s along the lane from its `from` node (unclamped), lateral offset, + = left of from -> to)."""
        length = self.length_m
        if length < 1e-9:
            return 0.0, math.hypot(x - self.x0, y - self.y0)
        ux, uy = (self.x1 - self.x0) / length, (self.y1 - self.y0) / length
        dx, dy = x - self.x0, y - self.y0
        return dx * ux + dy * uy, -dx * uy + dy * ux

    def distance(self, x: float, y: float) -> float:
        s, lat = self.frame(x, y)
        if 0.0 <= s <= self.length_m:
            return abs(lat)
        end = (self.x0, self.y0) if s < 0 else (self.x1, self.y1)
        return math.hypot(x - end[0], y - end[1])

    def contains(self, x: float, y: float, margin_m: float = 0.0) -> bool:
        return self.distance(x, y) <= self.width_m / 2 + margin_m


class Geometry:
    def __init__(self, graph: RouteGraph | None) -> None:
        self.graph = graph
        self.lanes: dict[str, LaneGeom] = {}
        if graph is None:
            return
        nodes = {n.id: n for n in graph.nodes}
        for lane in graph.lanes:
            a, b = nodes.get(lane.from_node), nodes.get(lane.to_node)
            if a is None or b is None:
                continue
            self.lanes[lane.id] = LaneGeom(lane.id, a.x, a.y, b.x, b.y, lane.width_m,
                                           lane.direction is LaneDirection.TWO_WAY, lane.passing_allowed,
                                           lane.speed_limit, lane.lock_zone_id)

    def in_zone(self, zone: str, x: float, y: float, margin_m: float) -> bool:
        """A pose (with a footprint margin) touches one of the zone's lanes."""
        return any(g.zone == zone and g.contains(x, y, margin_m) for g in self.lanes.values())

    def in_any_zone(self, x: float, y: float, margin_m: float) -> bool:
        """A pose (with a footprint margin) touches a lane of some lock zone."""
        return any(g.zone and g.contains(x, y, margin_m) for g in self.lanes.values())

    def lane_at(self, x: float, y: float) -> LaneGeom | None:
        best: tuple[float, LaneGeom] | None = None
        for g in self.lanes.values():
            d = g.distance(x, y)
            if d <= g.width_m / 2 and (best is None or d < best[0]):
                best = (d, g)
        return None if best is None else best[1]
