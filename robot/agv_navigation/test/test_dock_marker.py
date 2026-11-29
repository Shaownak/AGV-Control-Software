import math

import numpy as np

from agv_navigation.dock_marker import MarkerParams, detect, scan_points


def scan_of(segments: list[tuple[float, float, float, float]], n: int = 720, rmax: float = 12.0) -> np.ndarray:
    """Ranges of a 360 deg scan from the origin against line segments (x0, y0, x1, y1)."""
    angles = -math.pi + 2 * math.pi * np.arange(n) / n
    ranges = np.full(n, np.inf)
    for i, a in enumerate(angles):
        dx, dy = math.cos(a), math.sin(a)
        for x0, y0, x1, y1 in segments:
            ex, ey = x1 - x0, y1 - y0
            den = dx * ey - dy * ex
            if abs(den) < 1e-12:
                continue
            t = (x0 * ey - y0 * ex) / den
            u = (x0 * dy - y0 * dx) / den
            if t > 0 and 0 <= u <= 1:
                ranges[i] = min(ranges[i], t)
    return ranges


def test_detects_free_standing_plate_and_its_pose() -> None:
    # plate 0.4 m wide, 1.2 m ahead, turned by 10 deg; a wall far behind it
    yaw = math.radians(10)
    cx, cy = 1.2, 0.1
    hx, hy = -math.sin(yaw) * 0.2, math.cos(yaw) * 0.2
    segs = [(cx - hx, cy - hy, cx + hx, cy + hy), (4.0, -5.0, 4.0, 5.0)]
    pts = scan_points(scan_of(segs), -math.pi, 2 * math.pi / 720, 12.0)
    m = detect(pts, MarkerParams())
    assert m is not None
    assert math.hypot(m.x - cx, m.y - cy) < 0.03 and abs(m.yaw - yaw) < math.radians(3)
    assert abs(m.width_m - 0.4) < 0.05


def test_rejects_walls_wrong_widths_and_far_plates() -> None:
    p = MarkerParams()
    wall = scan_points(scan_of([(1.0, -3.0, 1.0, 3.0)]), -math.pi, 2 * math.pi / 720, 12.0)
    assert detect(wall, p) is None  # a long wall is not a plate
    wide = scan_points(scan_of([(1.0, -0.4, 1.0, 0.4)]), -math.pi, 2 * math.pi / 720, 12.0)
    assert detect(wide, p) is None
    far = scan_points(scan_of([(3.5, -0.2, 3.5, 0.2)]), -math.pi, 2 * math.pi / 720, 12.0)
    assert detect(far, p) is None  # beyond the search range
    touching = scan_points(scan_of([(1.0, -0.2, 1.0, 0.2), (1.0, 0.2, 1.6, 0.6)]), -math.pi, 2 * math.pi / 720,
                           12.0)
    assert detect(touching, p) is None  # attached to something else: not free-standing


def test_search_ahead_of_a_backwards_mounted_lidar() -> None:
    # plate 1.0 m behind the scan frame's x axis = ahead of the AGV when the LiDAR is mounted turned by pi
    pts = scan_points(scan_of([(-1.0, -0.2, -1.0, 0.2)]), -math.pi, 2 * math.pi / 720, 12.0)
    assert detect(pts, MarkerParams()) is None
    m = detect(pts, MarkerParams(), forward_rad=math.pi)
    assert m is not None and abs(m.x + 1.0) < 0.03 and abs(abs(m.yaw) - math.pi) < math.radians(3)
