"""Camera intrinsics calibration with a checkerboard (P3.6 camera wizard). No ROS here.

The engineer holds a printed checkerboard in front of the camera in different poses; every capture that finds
the board's inner corners adds a view; `solve()` runs OpenCV's calibrateCamera (fx, fy, cx, cy, k1, k2; no
tangential distortion, k3 fixed). The simulator renders synthetic board views from known intrinsics instead.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

SUBPIX_CRITERIA = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 1e-3)
SUBPIX_WINDOW_PX = (5, 5)


@dataclass(frozen=True)
class BoardParams:
    cols: int = 9  # inner corners per row
    rows: int = 6  # inner corners per column
    square_m: float = 0.025
    min_views: int = 8  # views needed before solving
    min_shift_px: float = 20.0  # a view must move the board this much (mean corner shift) to count as new

    def __post_init__(self) -> None:
        if not (3 <= self.cols <= 30 and 3 <= self.rows <= 30 and self.cols != self.rows):
            raise ValueError("board needs 3..30 inner corners per side, cols != rows (orientation)")
        if not 0.005 <= self.square_m <= 0.5:
            raise ValueError("square_m must be in [0.005, 0.5]")
        if not 3 <= self.min_views <= 50:
            raise ValueError("min_views must be in [3, 50]")

    def object_points(self) -> np.ndarray:
        grid = np.zeros((self.rows * self.cols, 3), np.float32)
        grid[:, :2] = np.mgrid[0 : self.cols, 0 : self.rows].T.reshape(-1, 2) * self.square_m
        return grid


@dataclass
class Collector:
    board: BoardParams = field(default_factory=BoardParams)
    views: list[np.ndarray] = field(default_factory=list)  # corner arrays (N, 1, 2)
    size: tuple[int, int] | None = None  # (width, height)

    def reset(self) -> None:
        self.views.clear()
        self.size = None

    def add(self, frame: np.ndarray) -> tuple[bool, str]:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        size = (gray.shape[1], gray.shape[0])
        if self.size is not None and size != self.size:
            return False, f"frame size changed to {size[0]}x{size[1]}"
        pattern = (self.board.cols, self.board.rows)
        found, corners = cv2.findChessboardCorners(
            gray, pattern, flags=cv2.CALIB_CB_ADAPTIVE_THRESH + cv2.CALIB_CB_NORMALIZE_IMAGE)
        if not found or corners is None:
            return False, f"no {self.board.cols}x{self.board.rows} checkerboard found"
        corners = cv2.cornerSubPix(gray, corners, SUBPIX_WINDOW_PX, (-1, -1), SUBPIX_CRITERIA)
        for v in self.views:
            if float(np.mean(np.linalg.norm(v - corners, axis=2))) < self.board.min_shift_px:
                return False, "board in nearly the same pose as an earlier view: move or tilt it"
        self.size = size
        self.views.append(corners)
        return True, f"view {len(self.views)} added"

    def solve(self) -> dict[str, Any]:
        """Intrinsics + RMS reprojection error (px). Raises ValueError with too few views."""
        if len(self.views) < self.board.min_views or self.size is None:
            raise ValueError(f"need {self.board.min_views} views, have {len(self.views)}")
        obj = [self.board.object_points()] * len(self.views)
        flags = cv2.CALIB_ZERO_TANGENT_DIST | cv2.CALIB_FIX_K3
        rms, k, dist, _, _ = cv2.calibrateCamera(obj, self.views, self.size, None, None, flags=flags)
        d = dist.ravel()
        return {"fx": float(k[0, 0]), "fy": float(k[1, 1]), "cx": float(k[0, 2]), "cy": float(k[1, 2]),
                "k1": float(d[0]), "k2": float(d[1]), "rms_px": float(rms), "views": len(self.views)}


# ------------------------------------------------------------------ synthetic views (simulator, tests)

# Board poses for synthetic views: (roll, pitch, yaw) in degrees, distance and sideways/vertical offset in m.
SYNTH_POSES: tuple[tuple[float, float, float, float, float, float], ...] = (
    (0, 0, 0, 0.55, 0.0, 0.0), (20, 0, 0, 0.6, -0.12, -0.06), (-20, 0, 0, 0.6, 0.12, 0.06),
    (0, 25, 0, 0.6, 0.12, -0.06), (0, -25, 0, 0.6, -0.12, 0.06), (15, 15, 10, 0.65, 0.0, -0.07),
    (-15, 15, -10, 0.65, 0.0, 0.07), (15, -15, 20, 0.7, -0.15, 0.0), (-15, -15, -20, 0.7, 0.15, 0.0),
    (0, 0, 30, 0.5, 0.06, 0.04), (25, 10, 0, 0.75, -0.06, 0.08), (-10, -25, 15, 0.55, 0.08, -0.05),
)


def _rotation(roll: float, pitch: float, yaw: float) -> np.ndarray:
    r, p, y = (math.radians(a) for a in (roll, pitch, yaw))
    rx = np.array([[1, 0, 0], [0, math.cos(r), -math.sin(r)], [0, math.sin(r), math.cos(r)]])
    ry = np.array([[math.cos(p), 0, math.sin(p)], [0, 1, 0], [-math.sin(p), 0, math.cos(p)]])
    rz = np.array([[math.cos(y), -math.sin(y), 0], [math.sin(y), math.cos(y), 0], [0, 0, 1]])
    out: np.ndarray = rz @ ry @ rx
    return out


def render_view(index: int, width: int, height: int, k: np.ndarray, board: BoardParams,
                dist: np.ndarray | None = None) -> np.ndarray:
    """A grey image with the checkerboard in SYNTH_POSES[index % n], seen through camera matrix k."""
    roll, pitch, yaw, z, tx, ty = SYNTH_POSES[index % len(SYNTH_POSES)]
    rot = _rotation(roll, pitch, yaw)
    sq = board.square_m
    w_m, h_m = (board.cols + 1) * sq, (board.rows + 1) * sq
    centre = np.array([w_m / 2 - sq, h_m / 2 - sq, 0.0])  # board centre in object coordinates
    rvec, _ = cv2.Rodrigues(rot)
    tvec = np.array([tx, ty, z]) - rot @ centre
    img = np.full((height, width), 200, np.uint8)
    dist = np.zeros(5) if dist is None else dist
    for i in range(-1, board.cols):  # squares incl. the outer ring of the inner-corner grid
        for j in range(-1, board.rows):
            if (i + j) % 2:
                continue
            quad = np.array([[i * sq, j * sq, 0], [(i + 1) * sq, j * sq, 0], [(i + 1) * sq, (j + 1) * sq, 0],
                             [i * sq, (j + 1) * sq, 0]], np.float64)
            pts, _ = cv2.projectPoints(quad, rvec, tvec, k, dist)
            cv2.fillConvexPoly(img, np.round(pts.reshape(-1, 2) * 16).astype(np.int32), 30, cv2.LINE_AA, 4)
    bgr: np.ndarray = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return bgr


def camera_matrix(fx: float, fy: float, cx: float, cy: float) -> np.ndarray:
    return np.array([[fx, 0.0, cx], [0.0, fy, cy], [0.0, 0.0, 1.0]])
