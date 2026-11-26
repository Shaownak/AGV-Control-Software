"""Camera frame sources: USB webcams through OpenCV (V4L2 or a GStreamer pipeline) and a synthetic scene for the
simulator. Frames are BGR uint8 (H, W, 3)."""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

Frame = npt.NDArray[np.uint8]


@dataclass(frozen=True)
class CameraParams:
    name: str
    device: str = "/dev/video0"  # TODO(hardware): udev symlinks /dev/agv_cam_front, /dev/agv_cam_rear
    width: int = 1280
    height: int = 720
    fps: float = 15.0
    pipeline: str = ""  # optional GStreamer pipeline ending in appsink (overrides device)

    def __post_init__(self) -> None:
        if not (160 <= self.width <= 3840 and 120 <= self.height <= 2160 and 1.0 <= self.fps <= 60.0):
            raise ValueError(f"camera {self.name}: unsupported size or rate")


class FrameSource(Protocol):
    def read(self) -> tuple[bool, Frame | None]: ...
    def close(self) -> None: ...


class OpenCvSource:
    """Rapoo C260 (UVC): MJPEG 1280x720 at 15 fps through V4L2, or a custom GStreamer pipeline."""

    def __init__(self, p: CameraParams) -> None:
        import cv2

        self._cv2 = cv2
        if p.pipeline:
            self.cap = cv2.VideoCapture(p.pipeline, cv2.CAP_GSTREAMER)
        else:
            self.cap = cv2.VideoCapture(p.device, cv2.CAP_V4L2)
            self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, p.width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, p.height)
            self.cap.set(cv2.CAP_PROP_FPS, p.fps)
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # latest frame, not a backlog
        if not self.cap.isOpened():
            raise OSError(f"camera {p.name}: cannot open {p.pipeline or p.device}")

    def read(self) -> tuple[bool, Frame | None]:
        ok, frame = self.cap.read()
        return bool(ok), frame if ok else None

    def close(self) -> None:
        self.cap.release()


@dataclass
class SceneObject:
    class_name: str
    w: float  # pixels
    h: float
    color: tuple[int, int, int]
    path: Callable[[float], tuple[float, float]]  # t -> top-left (x, y)


@dataclass
class MockSource:
    """Synthetic camera for the simulator: a floor, a timestamp bar and objects moving on fixed paths. The ground
    truth boxes are exposed so MockDetector can 'detect' them (the whole pipeline runs without a camera or model)."""

    p: CameraParams
    clock: Callable[[], float] = time.monotonic
    objects: list[SceneObject] = field(default_factory=list)
    truth: list[tuple[str, float, float, float, float]] = field(default_factory=list)

    def __post_init__(self) -> None:
        w, h = self.p.width, self.p.height
        phase = 0.0 if self.p.name == "front" else 1.7
        if not self.objects:
            self.objects = [
                SceneObject("person", 0.09 * w, 0.42 * h, (40, 90, 220),
                            lambda t: (w * (0.45 + 0.35 * math.sin(0.4 * t + phase)), 0.40 * h)),
                SceneObject("truck", 0.30 * w, 0.25 * h, (30, 160, 230),
                            lambda t: (w * (0.05 + 0.10 * math.sin(0.15 * t + phase)), 0.52 * h)),
            ]
        self._t0 = self.clock()
        rows = np.linspace(70, 150, h, dtype=np.float32)[:, None, None]
        self._floor = np.broadcast_to(rows, (h, w, 3)).astype(np.uint8).copy()

    def read(self) -> tuple[bool, Frame | None]:
        t = self.clock() - self._t0
        frame = self._floor.copy()
        frame[: self.p.height // 18, :, :] = (25, 25, 25)
        bar = int((t % 10.0) / 10.0 * self.p.width)  # moving bar: visibly live video
        frame[: self.p.height // 18, :bar, 1] = 160
        self.truth = []
        for obj in self.objects:
            x, y = obj.path(t)
            x0, y0 = int(max(0, x)), int(max(0, y))
            x1, y1 = int(min(self.p.width, x + obj.w)), int(min(self.p.height, y + obj.h))
            if x1 > x0 and y1 > y0:
                frame[y0:y1, x0:x1] = obj.color
                self.truth.append((obj.class_name, float(x0), float(y0), float(x1 - x0), float(y1 - y0)))
        return True, frame

    def close(self) -> None:
        return None


def open_source(p: CameraParams, mock: bool, clock: Callable[[], float] = time.monotonic) -> Any:
    return MockSource(p, clock) if mock else OpenCvSource(p)
