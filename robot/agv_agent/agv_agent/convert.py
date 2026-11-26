"""ROS sensor data -> fleet API messages (no ROS imports: plain numbers in, Pydantic models out)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from fleet_api.models import Detection, DetectionsMsg, Pose2D, ScanMsg, SonarMsg

MAX_SCAN_POINTS = 360  # ScanMsg limit (docs/fleet_api.md)
NO_RETURN_MM = 0
MAX_RANGE_MM = 65535


def _mm(r: float, range_min: float, range_max: float) -> int:
    if not math.isfinite(r) or r < range_min or r > range_max:
        return NO_RETURN_MM
    return max(1, min(MAX_RANGE_MM, round(r * 1000.0)))


def scan_to_msg(agv_id: int, stamp: float, ranges: Sequence[float], angle_min: float, angle_increment: float,
                range_min: float, range_max: float, laser_yaw: float, pose: tuple[float, float, float],
                max_points: int = MAX_SCAN_POINTS) -> ScanMsg:
    """Downsample a LaserScan to <= max_points beams. Angles become relative to base_link (adds the laser's
    mounting yaw); each output beam is the nearest valid return in its bin, so thin obstacles are kept."""
    n = len(ranges)
    if n == 0 or angle_increment <= 0:
        raise ValueError("empty scan")
    step = max(1, math.ceil(n / max_points))
    out: list[int] = []
    for i in range(0, n, step):
        valid = [r for r in ranges[i:i + step] if math.isfinite(r) and range_min <= r <= range_max]
        out.append(_mm(min(valid), range_min, range_max) if valid else NO_RETURN_MM)
    return ScanMsg(agv_id=agv_id, stamp=stamp, angle_min=angle_min + laser_yaw,
                   angle_increment=angle_increment * step, ranges_mm=out[:max_points],
                   pose=Pose2D(x=pose[0], y=pose[1], theta=pose[2]))


def sonar_to_msg(agv_id: int, stamp: float, ranges_m: Sequence[float], max_range_m: float) -> SonarMsg:
    """SonarArray (+inf = no echo) -> SonarMsg (0 = no echo)."""
    if len(ranges_m) != 8:
        raise ValueError("expected 8 sonar ranges")
    return SonarMsg(agv_id=agv_id, stamp=stamp, ranges_mm=[_mm(r, 0.0, max_range_m) for r in ranges_m])


def quaternion_yaw(x: float, y: float, z: float, w: float) -> float:
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


def localization_score(cov_xx: float, cov_yy: float, cov_tt: float) -> float:
    """AMCL covariance -> 0..1 (1 = confident): exp(-2 * spread), spread = position std (m) + half the heading std.
    Converged (~5 cm) ~ 0.83; a fresh initial pose (~0.22 m) ~ 0.45; lost (~0.5 m) ~ 0.12."""
    if not all(math.isfinite(c) and c >= 0 for c in (cov_xx, cov_yy, cov_tt)):
        return 0.0
    spread = math.sqrt(cov_xx + cov_yy) + 0.5 * math.sqrt(cov_tt)
    return max(0.0, min(1.0, math.exp(-2.0 * spread)))


def detections_to_msg(agv_id: int, stamp: float, camera: str, width: int, height: int, array: Any) -> DetectionsMsg:
    """vision_msgs/Detection2DArray (box centre + size, class name in hypothesis.class_id) -> DetectionsMsg
    (top-left pixel boxes)."""
    dets: list[Detection] = []
    for d in array.detections:
        if not d.results:
            continue
        hyp = d.results[0].hypothesis
        w, h = max(0.0, float(d.bbox.size_x)), max(0.0, float(d.bbox.size_y))
        dets.append(Detection(class_name=str(hyp.class_id), score=max(0.0, min(1.0, float(hyp.score))),
                              x=float(d.bbox.center.position.x) - w / 2.0, y=float(d.bbox.center.position.y) - h / 2.0,
                              w=w, h=h))
    return DetectionsMsg(agv_id=agv_id, stamp=stamp, camera=camera, image_width=width, image_height=height,
                         detections=dets)
