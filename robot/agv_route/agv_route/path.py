"""Geometry along a route: dense paths for the controller, progress of the AGV, lateral offsets for passing."""

from __future__ import annotations

import math
from collections.abc import Sequence

from fleet_api.formats import normalize_angle

from .planner import Leg, segment_projection

PathPose = tuple[float, float, float]  # x, y, yaw (map frame)


def progress_on(legs: Sequence[Leg], x: float, y: float, from_leg: int = 0) -> tuple[int, float]:
    """(index of the leg the AGV is on, metres travelled along that leg). Never goes back before `from_leg`:
    the AGV is on the first leg at or after it whose end it has not passed yet (closest of the next two)."""
    if not legs:
        return 0, 0.0
    best: tuple[float, int, float] | None = None
    for i in range(from_leg, min(len(legs), from_leg + 2)):
        leg = legs[i]
        d, t = segment_projection(x, y, leg.x0, leg.y0, leg.x1, leg.y1)
        if best is None or d < best[0] - 1e-6:
            best = (d, i, t * leg.length_m)
    assert best is not None
    _, i, s = best
    if i < len(legs) - 1 and s >= legs[i].length_m - 1e-6:
        return i + 1, 0.0
    return i, s


def remaining_m(legs: Sequence[Leg], leg_index: int, s_m: float, until_leg: int | None = None) -> float:
    """Distance from the AGV to the end of leg `until_leg` (default: the last leg)."""
    end = len(legs) - 1 if until_leg is None else until_leg
    if leg_index > end:
        return 0.0
    return max(0.0, legs[leg_index].length_m - s_m) + sum(legs[k].length_m for k in range(leg_index + 1, end + 1))


def distance_to_leg_start(legs: Sequence[Leg], leg_index: int, s_m: float, target: int) -> float:
    """Distance from the AGV to the start of leg `target` (0 when already on or past it)."""
    if target <= leg_index:
        return 0.0
    return remaining_m(legs, leg_index, s_m, target - 1)


def build_path(legs: Sequence[Leg], start: tuple[float, float], leg_index: int, end_leg: int, end_cut_m: float,
               spacing_m: float, final_yaw: float | None, offsets: dict[int, float] | None = None) -> list[PathPose]:
    """Poses from `start` along legs leg_index..end_leg, the last leg shortened by `end_cut_m` (stop line).
    `offsets` shifts whole legs sideways (m, + = left of the driving direction) for passing. Yaw follows the
    lane; the last pose gets `final_yaw` when given."""
    offsets = offsets or {}
    pts: list[tuple[float, float]] = [start]
    for k in range(leg_index, end_leg + 1):
        leg = legs[k]
        length = leg.length_m
        if length < 1e-9:
            continue
        ux, uy = (leg.x1 - leg.x0) / length, (leg.y1 - leg.y0) / length
        off = offsets.get(k, 0.0)
        ox, oy = -uy * off, ux * off
        # Start on the leg at the AGV's projection (first leg) or at the leg start.
        _, t0 = segment_projection(start[0], start[1], leg.x0, leg.y0, leg.x1, leg.y1) if k == leg_index else (0, 0)
        s0 = t0 * length
        s_end = length - (end_cut_m if k == end_leg else 0.0)
        if s_end <= s0:
            continue
        n = max(1, math.ceil((s_end - s0) / spacing_m))
        for j in range(1, n + 1):
            s = s0 + (s_end - s0) * j / n
            pts.append((leg.x0 + ux * s + ox, leg.y0 + uy * s + oy))
    poses: list[PathPose] = []
    for i, (px, py) in enumerate(pts):
        if i + 1 < len(pts):
            yaw = math.atan2(pts[i + 1][1] - py, pts[i + 1][0] - px)
        elif poses:
            yaw = poses[-1][2]
        else:
            yaw = legs[min(end_leg, len(legs) - 1)].yaw if legs else 0.0
        poses.append((px, py, yaw))
    if final_yaw is not None and poses:
        x, y, _ = poses[-1]
        poses[-1] = (x, y, normalize_angle(final_yaw))
    return poses


def distance_to_lanes(x: float, y: float, legs: Sequence[tuple[float, float, float, float]]) -> float:
    """Shortest distance from a point to a set of segments (x0, y0, x1, y1)."""
    return min((segment_projection(x, y, *seg)[0] for seg in legs), default=math.inf)
