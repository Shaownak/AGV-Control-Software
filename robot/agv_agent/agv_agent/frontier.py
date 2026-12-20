"""Edges of unexplored floor in a SLAM map (frontiers) and how far the robot has to drive to each. No ROS.

A frontier is a piece of floor the robot can reach that borders on unexplored space.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

BoolGrid = npt.NDArray[np.bool_]
Point = tuple[float, float]
OCCUPIED_MIN = 65  # occupancy values of slam_toolbox maps: -1 unknown, 0 free, 100 occupied
FREE_MAX = 25


@dataclass(frozen=True)
class ExploreParams:
    clearance_m: float = 0.25  # kept between the robot centre and obstacles when choosing goals
    start_clear_m: float = 0.35  # the LiDAR does not see the floor right around the robot: taken as free
    min_frontier_m: float = 0.4  # shorter pieces are gaps between laser beams, not rooms
    size_gain: float = 0.5  # metres of detour that one metre of frontier is worth
    reached_m: float = 0.4  # a frontier this close to an earlier goal has been looked at
    recheck_s: float = 4.0  # while driving: is the goal still worth it?
    goal_timeout_s: float = 120.0
    retry_s: float = 2.0  # pause between looks at the map when there is nothing to do
    done_looks: int = 3  # looks in a row without a frontier = map complete
    max_failures: int = 5  # failed goals in a row
    start_timeout_s: float = 90.0  # SLAM and Nav2 must be up by then
    max_time_s: float = 1800.0

    def __post_init__(self) -> None:
        if not all(v > 0 for v in (self.clearance_m, self.start_clear_m, self.min_frontier_m, self.reached_m,
                                   self.recheck_s, self.goal_timeout_s, self.retry_s, self.done_looks,
                                   self.max_failures, self.start_timeout_s, self.max_time_s)):
            raise ValueError("explore parameters must be > 0")


@dataclass(frozen=True)
class Frontier:
    x: float  # reachable point to drive to
    y: float
    size_m: float
    distance_m: float  # driving distance


def _disc(radius_cells: float) -> list[tuple[int, int]]:
    r = int(radius_cells)
    return [(dy, dx) for dy in range(-r, r + 1) for dx in range(-r, r + 1) if dy * dy + dx * dx <= radius_cells ** 2]


def _shift(a: BoolGrid, dy: int, dx: int) -> BoolGrid:
    h, w = a.shape
    out = np.zeros_like(a)
    if abs(dy) < h and abs(dx) < w:
        out[max(0, dy):h + min(0, dy), max(0, dx):w + min(0, dx)] = \
            a[max(0, -dy):h + min(0, -dy), max(0, -dx):w + min(0, -dx)]
    return out


def _grow(a: BoolGrid, offsets: Sequence[tuple[int, int]]) -> BoolGrid:
    out = np.zeros_like(a)
    for dy, dx in offsets:
        out |= _shift(a, dy, dx)
    return out


def find_frontiers(data: Sequence[int], width: int, height: int, resolution: float, origin: Point, robot: Point,
                   p: ExploreParams) -> list[Frontier]:
    """Frontiers the robot can reach, nearest driving distance first. `data`: row 0 = lowest y, as in ROS."""
    if width <= 0 or height <= 0 or len(data) != width * height:
        raise ValueError("map data does not fit its size")
    grid = np.asarray(data, dtype=np.int16).reshape(height, width)
    free, occupied = (grid >= 0) & (grid <= FREE_MAX), grid >= OCCUPIED_MIN
    rx, ry = (robot[0] - origin[0]) / resolution - 0.5, (robot[1] - origin[1]) / resolution - 0.5
    yy, xx = np.ogrid[:height, :width]
    near = np.asarray((yy - ry) ** 2 + (xx - rx) ** 2)
    free |= ~occupied & (near <= (p.start_clear_m / resolution) ** 2)
    unknown = ~free & ~occupied
    passable = free & ~_grow(occupied, _disc(p.clearance_m / resolution))
    if not passable.any():
        return []
    start = int(np.where(passable, near, np.inf).argmin())
    if math.sqrt(float(near.flat[start])) * resolution > 2 * p.start_clear_m:
        return []  # boxed in
    # Driving distance: wave over the passable floor, alternating 4- and 8-neighbour steps (close to a circle).
    steps = np.full(grid.shape, -1, dtype=np.int32)
    wave = np.zeros_like(passable)
    wave.flat[start] = True
    todo = passable & ~wave
    steps[wave] = k = 0
    while wave.any():
        k += 1
        grown = _shift(wave, 1, 0) | _shift(wave, -1, 0)
        sides = wave if k % 2 else wave | grown  # 4-neighbour step, then 8-neighbour step
        grown = grown | _shift(sides, 0, 1) | _shift(sides, 0, -1)
        wave = grown & todo
        todo &= ~wave
        steps[wave] = k
    edge = (steps >= 0) & _grow(unknown, [(0, 1), (0, -1), (1, 0), (-1, 0)])
    out = []
    left = {(int(r), int(c)) for r, c in np.argwhere(edge)}
    while left:
        group = [left.pop()]
        for r, c in group:
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    n = (r + dr, c + dc)
                    if n in left:
                        left.remove(n)
                        group.append(n)
        size = (max(max(r for r, _ in group) - min(r for r, _ in group),
                    max(c for _, c in group) - min(c for _, c in group)) + 1) * resolution
        if size < p.min_frontier_m:
            continue
        mr, mc = sum(r for r, _ in group) / len(group), sum(c for _, c in group) / len(group)
        r, c = min(group, key=lambda g: (g[0] - mr) ** 2 + (g[1] - mc) ** 2)
        out.append(Frontier(origin[0] + (c + 0.5) * resolution, origin[1] + (r + 0.5) * resolution, size,
                            float(steps[r, c]) * resolution))
    return sorted(out, key=lambda f: f.distance_m)
