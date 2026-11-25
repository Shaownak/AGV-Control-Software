"""2D world of wall segments and a vectorised LiDAR raycaster (no ROS; used by sim_scan and its tests).

World YAML:
    name: hall
    start_pose: [x_m, y_m, yaw_rad]       # where the AGV's odom origin sits in the world
    walls:                                 # polylines, each [[x, y], [x, y], ...] (closed if first == last)
      - [[0, 0], [30, 0], [30, 20], [0, 20], [0, 0]]
    boxes:                                 # axis-aligned obstacles [x_min, y_min, x_max, y_max]
      - [5, 5, 6, 12]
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
        if not segs:
            raise ValueError("world has no walls or boxes")
        sp = doc.get("start_pose", [0.0, 0.0, 0.0])
        return World(str(doc.get("name", "world")), (float(sp[0]), float(sp[1]), float(sp[2])),
                     np.asarray(segs, dtype=np.float64))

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
