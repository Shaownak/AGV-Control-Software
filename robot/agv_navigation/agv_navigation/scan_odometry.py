"""Robot movement from consecutive LiDAR scans (2D point-to-line ICP against a keyframe). No ROS.

For robots whose wheels do not measure movement (skid-steer test bot without encoders). The commanded movement is only
the first guess. In a direction the scan says nothing about (along a bare corridor) the guess is kept.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]
Pose = tuple[float, float, float]
MAX_STEP_DT_S = 0.5  # a longer gap between scans is not a movement but a restart


def wrap(a: float) -> float:
    return math.atan2(math.sin(a), math.cos(a))


def compose(a: Pose, b: Pose) -> Pose:
    c, s = math.cos(a[2]), math.sin(a[2])
    return a[0] + c * b[0] - s * b[1], a[1] + s * b[0] + c * b[1], wrap(a[2] + b[2])


def between(a: Pose, b: Pose) -> Pose:
    """Pose b seen from a."""
    c, s = math.cos(a[2]), math.sin(a[2])
    dx, dy = b[0] - a[0], b[1] - a[1]
    return c * dx + s * dy, -s * dx + c * dy, wrap(b[2] - a[2])


def transform(p: Pose, pts: FloatArray) -> FloatArray:
    c, s = math.cos(p[2]), math.sin(p[2])
    return np.asarray(pts @ np.array([[c, s], [-s, c]]) + np.array([p[0], p[1]]))


@dataclass(frozen=True)
class ScanOdomParams:
    max_points: int = 180  # points of the new scan used for matching
    max_ref_points: int = 360
    iterations: int = 15
    narrowing: int = 5  # iterations until the gate reaches gate_end_m
    gate_start_m: float = 0.5  # largest distance of matching points, first iteration ...
    gate_end_m: float = 0.1  # ... and last
    min_inliers: float = 0.5  # share of the points that must fit the keyframe
    max_rms_m: float = 0.04
    max_correction_m: float = 0.3  # a match further from the guess is not believed
    max_correction_rad: float = 0.5
    keyframe_dist_m: float = 0.25
    keyframe_angle_rad: float = 0.25
    neighbour_gap_m: float = 0.3  # neighbours further apart are not on the same surface
    normal_reach: int = 2  # neighbours on each side that give the direction of the surface
    min_information: float = 0.04  # share of the points that must constrain a direction


@dataclass
class _Reference:
    points: FloatArray
    normals: FloatArray


def _thin(pts: FloatArray, limit: int) -> FloatArray:
    return pts if len(pts) <= limit else pts[np.linspace(0, len(pts) - 1, limit).astype(int)]


def make_reference(pts: FloatArray, p: ScanOdomParams) -> _Reference:
    """Points in scan order with the normal of the surface they lie on."""
    pts = _thin(pts, p.max_ref_points)
    a, b = pts, pts
    for k in range(1, p.normal_reach + 1):  # as far along the surface as it is unbroken: range noise averages out
        for sign in (1, -1):
            far, end = np.roll(pts, sign * k, axis=0), a if sign > 0 else b
            joined = (np.linalg.norm(far - end, axis=1) < p.neighbour_gap_m) & (
                np.linalg.norm(end - pts, axis=1) > 0 if k > 1 else True)
            end = np.where(joined[:, None], far, end)
            a, b = (end, b) if sign > 0 else (a, end)
    t = b - a
    n = np.linalg.norm(t, axis=1)
    ok = n > 1e-6
    t = t[ok] / n[ok][:, None]
    return _Reference(pts[ok], np.column_stack([-t[:, 1], t[:, 0]]))


def nearest(ref: _Reference, q: FloatArray) -> tuple[npt.NDArray[np.int64], FloatArray]:
    """Index of and squared distance to the nearest reference point of every point."""
    a, b = q.astype(np.float32), ref.points.astype(np.float32)
    dx, dy = np.subtract.outer(a[:, 0], b[:, 0]), np.subtract.outer(a[:, 1], b[:, 1])
    d2 = dx * dx + dy * dy
    j = d2.argmin(axis=1)
    return j, d2[np.arange(len(q)), j].astype(np.float64)


def match(ref: _Reference, pts: FloatArray, guess: Pose, p: ScanOdomParams) -> Pose | None:
    """Pose of the new scan in the keyframe, or None when the scans do not fit together."""
    pts = _thin(pts, p.max_points)
    if len(pts) < 30 or len(ref.points) < 30:
        return None
    pose = guess
    for k in range(p.iterations):
        gate = max(p.gate_end_m, p.gate_start_m * (p.gate_end_m / p.gate_start_m) ** (k / p.narrowing))
        q = transform(pose, pts)
        j, d2 = nearest(ref, q)
        use = d2 < gate * gate
        if use.mean() < p.min_inliers / 2:
            return None
        q, n = q[use], ref.normals[j[use]]
        r = ((q - ref.points[j[use]]) * n).sum(axis=1)
        w = 1.0 / np.maximum(1.0, np.abs(r) / 0.03)  # Huber: moving people must not pull the match
        rel = q - np.array(pose[:2])
        jac = np.column_stack([n, rel[:, 0] * n[:, 1] - rel[:, 1] * n[:, 0]])  # rotation about the robot
        h = (jac * w[:, None]).T @ jac
        val, vec = np.linalg.eigh(h)
        keep = val > p.min_information * len(q)
        g = vec.T @ (jac.T @ (w * r))
        step = -(vec @ np.where(keep, g / np.where(keep, val, 1.0), 0.0))
        pose = (pose[0] + float(step[0]), pose[1] + float(step[1]), wrap(pose[2] + float(step[2])))
        if k >= p.narrowing and float(np.abs(step).max()) < 1e-4:
            break
    q = transform(pose, pts)
    j, d2 = nearest(ref, q)
    r = np.abs(((q - ref.points[j]) * ref.normals[j]).sum(axis=1))
    inlier = (d2 < (2 * p.gate_end_m) ** 2) & (r < p.gate_end_m)
    moved = between(guess, pose)
    if (inlier.mean() < p.min_inliers or math.sqrt(float((r[inlier] ** 2).mean())) > p.max_rms_m
            or math.hypot(moved[0], moved[1]) > p.max_correction_m or abs(moved[2]) > p.max_correction_rad):
        return None
    return pose


@dataclass
class ScanOdometry:
    params: ScanOdomParams = field(default_factory=ScanOdomParams)
    pose: Pose = (0.0, 0.0, 0.0)  # odom frame
    twist: Pose = (0.0, 0.0, 0.0)  # robot frame, per second
    ok: bool = False  # the last scan matched
    _ref: _Reference | None = None
    _key: Pose = (0.0, 0.0, 0.0)
    _last_t: float | None = None

    def update(self, t: float, pts: FloatArray, wheel_delta: Pose | None = None) -> bool:
        """Add a scan (points in the robot frame, in scan order). `wheel_delta` = movement since the last scan as the
        base driver believes it; None = assume the last speed continues. Returns whether the scan matched."""
        dt = 0.0 if self._last_t is None else t - self._last_t
        if self._last_t is not None and dt <= 0.0:
            return self.ok  # duplicate or out of order
        self._last_t = t
        if self._ref is None or dt > MAX_STEP_DT_S:
            self._set_key(pts)
            self.twist, self.ok = (0.0, 0.0, 0.0), len(pts) >= 30
            return self.ok
        steady = (self.twist[0] * dt, self.twist[1] * dt, self.twist[2] * dt)
        found = None
        for step in ((wheel_delta, steady) if wheel_delta is not None else (steady,)):
            guess = compose(self.pose, step)
            rel = match(self._ref, pts, between(self._key, guess), self.params)
            if rel is not None:
                found = compose(self._key, rel)
                break
        self.ok = found is not None
        new = found if found is not None else compose(self.pose, wheel_delta or (0.0, 0.0, 0.0))
        move = between(self.pose, new)
        self.twist = (move[0] / dt, move[1] / dt, move[2] / dt)
        self.pose = new
        since = between(self._key, new)
        if (not self.ok or math.hypot(since[0], since[1]) > self.params.keyframe_dist_m
                or abs(since[2]) > self.params.keyframe_angle_rad):
            self._set_key(pts)
        return self.ok

    def _set_key(self, pts: FloatArray) -> None:
        self._key = self.pose
        self._ref = make_reference(pts, self.params) if len(pts) >= 30 else _Reference(np.empty((0, 2)),
                                                                                     np.empty((0, 2)))
