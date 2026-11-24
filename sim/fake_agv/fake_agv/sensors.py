"""Very small 2D ray caster for synthetic LiDAR and sonar data."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Room:
    """Axis-aligned rectangular hall, metres."""

    xmin: float = 0.0
    ymin: float = 0.0
    xmax: float = 30.0
    ymax: float = 20.0

    def contains(self, x: float, y: float) -> bool:
        return self.xmin < x < self.xmax and self.ymin < y < self.ymax


def _ray_room(x: float, y: float, dx: float, dy: float, room: Room) -> float:
    best = math.inf
    if dx > 1e-12:
        best = min(best, (room.xmax - x) / dx)
    elif dx < -1e-12:
        best = min(best, (room.xmin - x) / dx)
    if dy > 1e-12:
        best = min(best, (room.ymax - y) / dy)
    elif dy < -1e-12:
        best = min(best, (room.ymin - y) / dy)
    return best if best >= 0 else math.inf


def _ray_circle(x: float, y: float, dx: float, dy: float, cx: float, cy: float, r: float) -> float:
    fx, fy = x - cx, y - cy
    b = fx * dx + fy * dy
    c = fx * fx + fy * fy - r * r
    disc = b * b - c
    if disc < 0:
        return math.inf
    sq = math.sqrt(disc)
    for t in (-b - sq, -b + sq):
        if t > 1e-6:
            return t
    return math.inf


def cast(
    x: float,
    y: float,
    angle: float,
    room: Room,
    obstacles: Iterable[tuple[float, float, float]],
    max_range_m: float,
) -> float:
    """Distance along `angle` (map frame) to the first wall or circular obstacle; inf beyond max range."""
    dx, dy = math.cos(angle), math.sin(angle)
    best = _ray_room(x, y, dx, dy, room)
    for cx, cy, r in obstacles:
        best = min(best, _ray_circle(x, y, dx, dy, cx, cy, r))
    return best if best <= max_range_m else math.inf


def to_mm(distance_m: float) -> int:
    """Encode a range for the fleet API: 0 = no return, else clamp to u16 millimetres."""
    if not math.isfinite(distance_m):
        return 0
    return max(1, min(65_535, round(distance_m * 1000.0)))
