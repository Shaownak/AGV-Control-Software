"""Shortest paths over a route graph (Dijkstra on lane lengths)."""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

from fleet_api.formats import RouteGraph


@dataclass(frozen=True)
class PathPoint:
    node_id: str
    x: float
    y: float
    lane_id: str  # lane used to reach this point ("" for the start)
    speed_limit_m_s: float


def nearest_node(graph: RouteGraph, x: float, y: float) -> str | None:
    best: tuple[float, str] | None = None
    for n in graph.nodes:
        d = math.hypot(n.x - x, n.y - y)
        if best is None or d < best[0]:
            best = (d, n.id)
    return None if best is None else best[1]


def shortest_path(graph: RouteGraph, start: str, goal: str) -> list[PathPoint] | None:
    """Node sequence from start to goal (inclusive), or None if unreachable."""
    nodes = {n.id: n for n in graph.nodes}
    if start not in nodes or goal not in nodes:
        return None
    adj = graph.adjacency()
    dist: dict[str, float] = {start: 0.0}
    prev: dict[str, tuple[str, str, float]] = {}
    heap: list[tuple[float, str]] = [(0.0, start)]
    while heap:
        d, cur = heapq.heappop(heap)
        if cur == goal:
            break
        if d > dist.get(cur, math.inf):
            continue
        for nxt, lane in adj.get(cur, []):
            a, b = nodes[cur], nodes[nxt]
            nd = d + math.hypot(b.x - a.x, b.y - a.y)
            if nd < dist.get(nxt, math.inf):
                dist[nxt] = nd
                prev[nxt] = (cur, lane.id, lane.speed_limit)
                heapq.heappush(heap, (nd, nxt))
    if goal not in dist:
        return None
    out: list[PathPoint] = []
    cur = goal
    while cur != start:
        p, lane_id, speed = prev[cur]
        n = nodes[cur]
        out.append(PathPoint(cur, n.x, n.y, lane_id, speed))
        cur = p
    s = nodes[start]
    out.append(PathPoint(start, s.x, s.y, "", math.inf))
    out.reverse()
    return out
