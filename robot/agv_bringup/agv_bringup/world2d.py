"""2D world of wall segments and a vectorised LiDAR raycaster (no ROS; used by sim_scan and its tests).

World YAML:
    name: hall
    start_pose: [x_m, y_m, yaw_rad]       # where the AGV's odom origin sits in the world
    walls:                                 # polylines, each [[x, y], [x, y], ...] (closed if first == last)
      - [[0, 0], [30, 0], [30, 20], [0, 20], [0, 0]]
    boxes:                                 # axis-aligned obstacles [x_min, y_min, x_max, y_max]
      - [5, 5, 6, 12]
    docks:                                 # charging docks: docked base pose [x, y, yaw] (= route graph dock node)
      - [27, 10, 0.0]                      # adds the marker plate ahead of it (seen by the LiDAR)
    dock_marker_distance_m: 0.7            # plate centre ahead of the docked base (agv_navigation dock_marker)
    dock_marker_width_m: 0.4
    dock_contact_tolerance_m: 0.06         # base this close to the docked pose (and heading within 0.15 rad) =
                                           # charging contacts closed
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
import yaml

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class World:
    name: str
    start_pose: tuple[float, float, float]
    segments: FloatArray  # (N, 4): x1, y1, x2, y2
    docks: tuple[tuple[float, float, float], ...] = ()  # docked base poses
    contact_tolerance_m: float = 0.06
    contact_yaw_tolerance_rad: float = 0.15

    def dock_contact(self, x: float, y: float, yaw: float) -> int:
        """Index of the dock whose charging contacts the base at (x, y, yaw) closes, or -1."""
        for i, (dx, dy, dyaw) in enumerate(self.docks):
            yaw_err = abs(math.atan2(math.sin(yaw - dyaw), math.cos(yaw - dyaw)))
            if math.hypot(x - dx, y - dy) <= self.contact_tolerance_m and yaw_err <= self.contact_yaw_tolerance_rad:
                return i
        return -1

    @staticmethod
    def from_dict(doc: dict) -> World:  # type: ignore[type-arg]
        segs: list[tuple[float, float, float, float]] = []
        for line in doc.get("walls", []):
            pts = [(float(p[0]), float(p[1])) for p in line]
            if len(pts) < 2:
                raise ValueError("a wall needs at least two points")
            segs += [(a[0], a[1], b[0], b[1]) for a, b in itertools.pairwise(pts)]
        for box in doc.get("boxes", []):
            x0, y0, x1, y1 = (float(v) for v in box)
            if not (x0 < x1 and y0 < y1):
                raise ValueError(f"box {box} must be [x_min, y_min, x_max, y_max]")
            segs += [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]
        docks = tuple((float(d[0]), float(d[1]), float(d[2])) for d in doc.get("docks", []))
        dist = float(doc.get("dock_marker_distance_m", 0.7))
        half = float(doc.get("dock_marker_width_m", 0.4)) / 2
        for x, y, yaw in docks:  # the marker plate, perpendicular to the docking direction
            cx, cy = x + dist * math.cos(yaw), y + dist * math.sin(yaw)
            nx, ny = -math.sin(yaw) * half, math.cos(yaw) * half
            segs.append((cx - nx, cy - ny, cx + nx, cy + ny))
        if not segs:
            raise ValueError("world has no walls or boxes")
        sp = doc.get("start_pose", [0.0, 0.0, 0.0])
        return World(str(doc.get("name", "world")), (float(sp[0]), float(sp[1]), float(sp[2])),
                     np.asarray(segs, dtype=np.float64), docks, float(doc.get("dock_contact_tolerance_m", 0.06)))

    @staticmethod
    def load(path: str | Path) -> World:
        return World.from_dict(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def compose(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    """Pose b expressed in frame a -> pose in a's parent frame."""
    c, s = math.cos(a[2]), math.sin(a[2])
    return a[0] + c * b[0] - s * b[1], a[1] + s * b[0] + c * b[1], a[2] + b[2]


def raycast(world: World, x: float, y: float, angles: FloatArray, max_range: float) -> FloatArray:
    """Distance along each world-frame angle from (x, y) to the nearest segment; inf beyond max_range."""
    dx, dy = np.cos(angles)[:, None], np.sin(angles)[:, None]  # (B, 1)
    s = world.segments
    ex, ey = (s[:, 2] - s[:, 0])[None, :], (s[:, 3] - s[:, 1])[None, :]  # (1, N)
    wx, wy = (s[:, 0] - x)[None, :], (s[:, 1] - y)[None, :]
    denom = dx * ey - dy * ex  # cross(d, e)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (wx * ey - wy * ex) / denom  # along the ray
        u = (wx * dy - wy * dx) / denom  # along the segment
    hit = (np.abs(denom) > 1e-12) & (t > 1e-6) & (u >= 0.0) & (u <= 1.0)
    dist = np.where(hit, t, np.inf).min(axis=1)
    dist[dist > max_range] = np.inf
    return dist


def rasterize(world: World, resolution_m: float = 0.05, margin_m: float = 1.0
              ) -> tuple[int, int, float, float, list[int]]:
    """Occupancy grid of the world (0 free, 100 occupied, row 0 = bottom) covering the walls plus a margin.

    Returns (width, height, origin_x, origin_y, data) in the world frame, ready for agv_agent.maps.grid_to_mapdoc.
    Everything inside the bounds is known (a simulated, already mapped site).
    """
    if not 0 < resolution_m <= 1.0:
        raise ValueError("resolution_m must be in (0, 1]")
    s = world.segments
    x0, y0 = float(min(s[:, 0].min(), s[:, 2].min())) - margin_m, float(min(s[:, 1].min(), s[:, 3].min())) - margin_m
    x1, y1 = float(max(s[:, 0].max(), s[:, 2].max())) + margin_m, float(max(s[:, 1].max(), s[:, 3].max())) + margin_m
    width, height = math.ceil((x1 - x0) / resolution_m), math.ceil((y1 - y0) / resolution_m)
    grid = np.zeros((height, width), dtype=np.int8)
    for ax, ay, bx, by in s:
        steps = max(1, math.ceil(math.hypot(bx - ax, by - ay) / (resolution_m / 2)))
        t = np.linspace(0.0, 1.0, steps + 1)
        cols = np.floor((ax + (bx - ax) * t - x0) / resolution_m).astype(int)
        rows = np.floor((ay + (by - ay) * t - y0) / resolution_m).astype(int)
        ok = (cols >= 0) & (cols < width) & (rows >= 0) & (rows < height)
        grid[rows[ok], cols[ok]] = 100
    return width, height, x0, y0, [int(v) for v in grid.ravel()]
