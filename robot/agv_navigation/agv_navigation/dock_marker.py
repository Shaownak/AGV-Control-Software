"""LiDAR dock marker detection (no ROS): a flat plate of known width at the dock, seen as a short straight segment.

TODO(hardware): the marker design is not fixed yet. This detector assumes a flat plate `marker_width_m` wide
(default 0.40 m), mounted upright at LiDAR height with free space on both sides, facing along the dock lane. It
must stand far enough ahead of the docked AGV that the front sonar (0.30 m from the base) stays outside the Mega's
sonar stop distance (250 mm) and the collision-monitor stop zone (0.40 m): `marker_distance_m` >= 0.6 m.

Detection: scan points in front of the AGV (within `search_range_m` and `search_half_angle_rad`) are split into
clusters at gaps; a cluster whose length matches the plate width within `width_tolerance_m`, that is straight
(RMS distance to its fitted line below `max_rms_m`) and stands free (no other return within `clearance_m` of its
ends) is the marker. The pose returned is the plate centre with the plate's normal pointing away from the AGV, in
the scan frame — the docking server uses that x axis as the dock's direction.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class MarkerParams:
    marker_width_m: float = 0.40  # TODO(hardware): plate width
    width_tolerance_m: float = 0.08
    max_rms_m: float = 0.015  # straightness of the plate's returns
    search_range_m: float = 2.5  # look this far ahead
    search_half_angle_rad: float = 0.6  # +- around the scan frame's x axis
    cluster_gap_m: float = 0.08  # a gap larger than this between neighbouring returns splits clusters
    clearance_m: float = 0.10  # free space required beyond each end of the plate
    min_points: int = 6

    def __post_init__(self) -> None:
        for name in ("marker_width_m", "width_tolerance_m", "max_rms_m", "search_range_m", "search_half_angle_rad",
                     "cluster_gap_m", "clearance_m"):
            if not getattr(self, name) > 0:
                raise ValueError(f"{name} must be > 0")
        if self.min_points < 3:
            raise ValueError("min_points must be >= 3")


@dataclass(frozen=True)
class Marker:
    x: float  # plate centre, scan frame
    y: float
    yaw: float  # plate normal, pointing away from the sensor
    width_m: float
    rms_m: float


def scan_points(ranges: FloatArray, angle_min: float, angle_increment: float, range_max: float) -> FloatArray:
    """(N, 2) points of the valid returns, in scan order."""
    angles = angle_min + angle_increment * np.arange(len(ranges))
    ok = np.isfinite(ranges) & (ranges > 0.0) & (ranges < range_max)
    r, a = ranges[ok], angles[ok]
    return np.stack([r * np.cos(a), r * np.sin(a)], axis=1)


def detect(points: FloatArray, p: MarkerParams, forward_rad: float = 0.0) -> Marker | None:
    """The best marker candidate (closest to straight ahead) or None. `forward_rad` = the AGV's forward direction in
    the scan frame (the RPLIDAR is mounted turned by pi on this AGV)."""
    if len(points) < p.min_points:
        return None
    rng = np.hypot(points[:, 0], points[:, 1])
    ang = np.arctan2(np.sin(np.arctan2(points[:, 1], points[:, 0]) - forward_rad),
                     np.cos(np.arctan2(points[:, 1], points[:, 0]) - forward_rad))
    inside = (rng <= p.search_range_m) & (np.abs(ang) <= p.search_half_angle_rad)
    pts = points[inside]
    if len(pts) < p.min_points:
        return None
    rel = np.arctan2(pts[:, 1], pts[:, 0]) - forward_rad
    order = np.argsort(np.arctan2(np.sin(rel), np.cos(rel)))
    pts = pts[order]
    gaps = np.hypot(*np.diff(pts, axis=0).T)
    breaks = np.flatnonzero(gaps > p.cluster_gap_m) + 1
    clusters = np.split(pts, breaks)
    best: Marker | None = None
    for i, c in enumerate(clusters):
        if len(c) < p.min_points:
            continue
        centre = c.mean(axis=0)
        _, s, vt = np.linalg.svd(c - centre, full_matrices=False)
        direction = vt[0]
        along = (c - centre) @ direction
        width = float(along.max() - along.min())
        rms = float(s[1] / math.sqrt(len(c))) if len(s) > 1 else 0.0
        if abs(width - p.marker_width_m) > p.width_tolerance_m or rms > p.max_rms_m:
            continue
        ends = [centre + direction * along.min(), centre + direction * along.max()]
        others = np.concatenate([clusters[j] for j in range(len(clusters)) if j != i]) if len(clusters) > 1 \
            else np.empty((0, 2))
        if len(others) and any(np.min(np.hypot(*(others - e).T)) < p.clearance_m for e in ends):
            continue  # part of a longer wall or touching something: not the free-standing plate
        normal = np.array([-direction[1], direction[0]])
        if normal @ centre < 0:
            normal = -normal  # away from the sensor
        cand = Marker(float(centre[0]), float(centre[1]), math.atan2(normal[1], normal[0]), width, rms)
        if best is None or _off_axis(cand, forward_rad) < _off_axis(best, forward_rad):
            best = cand
    return best


def _off_axis(m: Marker, forward_rad: float) -> float:
    d = math.atan2(m.y, m.x) - forward_rad
    return abs(math.atan2(math.sin(d), math.cos(d)))
