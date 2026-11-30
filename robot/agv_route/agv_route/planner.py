"""Routes over the stored route graph: where the AGV joins the graph, and the cheapest lane sequence to a node.

Lane direction is respected (a one-way lane is never driven backwards, also not when joining from the middle of
it), lanes in `blocked` are skipped (reroute).
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Mapping
from dataclasses import dataclass

from fleet_api.formats import RouteGraph, RouteLane

from .params import RouteParams


@dataclass(frozen=True)
class Leg:
    """One straight piece of a route. `lane_id` is "" for the join segment from the AGV to the graph."""

    lane_id: str
    from_node: str  # "" when the leg starts at the AGV (join segment or part of a lane)
    to_node: str
    x0: float
    y0: float
    x1: float
    y1: float
    speed_limit_m_s: float
    width_m: float
    passing_allowed: bool
    lock_zone_id: str | None

    @property
    def length_m(self) -> float:
        return math.hypot(self.x1 - self.x0, self.y1 - self.y0)

    @property
    def yaw(self) -> float:
        return math.atan2(self.y1 - self.y0, self.x1 - self.x0)


@dataclass(frozen=True)
class Route:
    goal_node: str
    legs: tuple[Leg, ...]
    goal_heading: float | None  # rad, None = keep the last lane's direction

    @property
    def length_m(self) -> float:
        return sum(leg.length_m for leg in self.legs)

    @property
    def lane_ids(self) -> list[str]:
        return [leg.lane_id for leg in self.legs if leg.lane_id]


def segment_projection(px: float, py: float, x0: float, y0: float, x1: float, y1: float) -> tuple[float, float]:
    """(distance from the point to the segment, position along it 0..1)."""
    dx, dy = x1 - x0, y1 - y0
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / length2))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy)), t


class RoutePlanner:
    def __init__(self, graph: RouteGraph, params: RouteParams | None = None) -> None:
        self.graph = graph
        self.p = params or RouteParams()
        self.nodes = {n.id: n for n in graph.nodes}
        self.adj = graph.adjacency()

    def _leg(self, lane: RouteLane, a: str, b: str, start: tuple[float, float] | None = None) -> Leg:
        na, nb = self.nodes[a], self.nodes[b]
        x0, y0 = start if start is not None else (na.x, na.y)
        return Leg(lane.id, "" if start is not None else a, b, x0, y0, nb.x, nb.y, lane.speed_limit, lane.width_m,
                   lane.passing_allowed, lane.lock_zone_id)

    def lane_under(self, x: float, y: float) -> tuple[RouteLane, float] | None:
        """The lane the AGV stands on (closest, within its width), with the position along it (0..1)."""
        best: tuple[float, RouteLane, float] | None = None
        for lane in self.graph.lanes:
            a, b = self.nodes.get(lane.from_node), self.nodes.get(lane.to_node)
            if a is None or b is None:
                continue
            d, t = segment_projection(x, y, a.x, a.y, b.x, b.y)
            if d <= lane.width_m / 2 + self.p.lane_capture_margin_m and (best is None or d < best[0]):
                best = (d, lane, t)
        return None if best is None else (best[1], best[2])

    def nearest_node(self, x: float, y: float) -> tuple[str, float] | None:
        best: tuple[str, float] | None = None
        for n in self.graph.nodes:
            d = math.hypot(n.x - x, n.y - y)
            if best is None or d < best[1]:
                best = (n.id, d)
        return best

    def _dijkstra(self, starts: dict[str, float], blocked: frozenset[str]) -> tuple[dict[str, float],
                                                                                    dict[str, tuple[str, RouteLane]]]:
        dist = dict(starts)
        prev: dict[str, tuple[str, RouteLane]] = {}
        heap = [(d, n) for n, d in starts.items()]
        heapq.heapify(heap)
        while heap:
            d, cur = heapq.heappop(heap)
            if d > dist.get(cur, math.inf):
                continue
            for nxt, lane in self.adj.get(cur, []):
                if lane.id in blocked:
                    continue
                a, b = self.nodes[cur], self.nodes[nxt]
                nd = d + math.hypot(b.x - a.x, b.y - a.y)
                if nd < dist.get(nxt, math.inf):
                    dist[nxt] = nd
                    prev[nxt] = (cur, lane)
                    heapq.heappush(heap, (nd, nxt))
        return dist, prev

    def plan(self, x: float, y: float, goal: str, blocked: frozenset[str] = frozenset(),
             blocked_toward: Mapping[str, str] | None = None) -> Route | str:
        """Route from the AGV at (x, y) to node `goal`, or the reason there is none. `blocked_toward` = for a blocked
        lane, the node the blockage lies toward: standing on that lane, the AGV may still leave it by its other end
        (two-way lanes only), e.g. back out of a lane blocked by a broken-down AGV ahead."""
        if goal not in self.nodes:
            return f"unknown node {goal}"
        # Entry legs: from the AGV onto the graph. Standing on a lane, the AGV may continue to either end it is
        # allowed to drive to; near a node, it joins there with a short straight segment.
        entries: dict[str, Leg] = {}
        on = self.lane_under(x, y)
        if on is not None:
            lane, _t = on
            ends = [lane.to_node] + ([lane.from_node] if lane.direction.value == "two_way" else [])
            if lane.id in blocked:
                toward = (blocked_toward or {}).get(lane.id, "")
                ends = [e for e in ends if toward and e != toward]
            for end in ends:
                other = lane.from_node if end == lane.to_node else lane.to_node
                entries[end] = self._leg(lane, other, end, start=(x, y))
        near = self.nearest_node(x, y)
        if near is not None and near[1] <= self.p.join_max_dist_m and near[0] not in entries:
            n = self.nodes[near[0]]
            entries[near[0]] = Leg("", "", n.id, x, y, n.x, n.y, self.p.join_speed_m_s, 0.0, False, None)
        if not entries:
            where = f"{near[1]:.1f} m from node {near[0]}" if near else "no nodes"
            return f"AGV is not on the route graph ({where})"
        dist, prev = self._dijkstra({n: leg.length_m for n, leg in entries.items()}, blocked)
        if goal not in dist:
            return f"no path to {goal}" + (f" avoiding {', '.join(sorted(blocked))}" if blocked else "")
        legs: list[Leg] = []
        cur = goal
        while cur not in entries or (cur in prev and dist[cur] < entries[cur].length_m - 1e-9):
            p, lane = prev[cur]
            legs.append(self._leg(lane, p, cur))
            cur = p
        entry = entries[cur]
        if entry.length_m > 1e-3:
            legs.append(entry)
        legs.reverse()
        return Route(goal, tuple(legs), self.nodes[goal].heading)
