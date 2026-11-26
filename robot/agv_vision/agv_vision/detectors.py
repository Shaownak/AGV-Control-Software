"""Object detectors behind one interface: Hailo-8 (AI HAT+, HEF model), CPU fallback (ONNX model through OpenCV DNN),
a mock for the simulator, and 'none'.

Models are NOT shipped: put a compiled HEF (hailo_model) and/or an ONNX export (cpu_model) on the AGV's data volume.
TODO(hardware/licence): choose the model (YOLOv8s/YOLO11s per spec; mind the Ultralytics AGPL-3.0 licence) and
compile it for Hailo-8 with the Hailo Dataflow Compiler. `make_detector` picks the best available backend and says
why, so the health report can explain a fallback.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from .sources import Frame, MockSource
from .yolo import COCO_CLASSES, Box, decode_hailo_nms, decode_yolov8, letterbox, letterbox_params

DEFAULT_INPUT_SIZE = 640


@dataclass(frozen=True)
class DetectorParams:
    backend: str = "auto"  # auto | hailo | cpu | mock | none
    hailo_model: str = "/data/models/yolov8s.hef"
    cpu_model: str = "/data/models/yolov8n.onnx"
    input_size: int = DEFAULT_INPUT_SIZE
    score_threshold: float = 0.45
    iou_threshold: float = 0.5
    classes: tuple[str, ...] = ()  # report only these classes ("" = all)

    def __post_init__(self) -> None:
        if self.backend not in ("auto", "hailo", "cpu", "mock", "none"):
            raise ValueError("backend must be auto, hailo, cpu, mock or none")
        if not (0.0 < self.score_threshold < 1.0 and 0.0 < self.iou_threshold < 1.0):
            raise ValueError("thresholds must be in (0, 1)")
        if self.input_size % 32 or not 160 <= self.input_size <= 1280:
            raise ValueError("input_size must be a multiple of 32 in [160, 1280]")


class Detector(Protocol):
    name: str

    def detect(self, frame: Frame) -> list[Box]: ...


class NullDetector:
    name = "none"

    def detect(self, frame: Frame) -> list[Box]:
        return []


class MockDetector:
    """Reports the synthetic scene's ground truth (sim only), with a fixed score."""

    name = "mock"

    def __init__(self, source: MockSource, score: float = 0.9) -> None:
        self.source, self.score = source, score

    def detect(self, frame: Frame) -> list[Box]:
        return [Box(COCO_CLASSES.index(c) if c in COCO_CLASSES else -1, c, self.score, x, y, w, h)
                for c, x, y, w, h in self.source.truth]


class CpuYoloDetector:
    """YOLOv8/YOLO11 ONNX export on the CPU through OpenCV DNN (the spec's 'YOLO nano' fallback)."""

    name = "cpu"

    def __init__(self, p: DetectorParams) -> None:
        import cv2

        self._cv2, self.p = cv2, p
        self.net = cv2.dnn.readNetFromONNX(p.cpu_model)

    def detect(self, frame: Frame) -> list[Box]:
        h, w = frame.shape[:2]
        img, lb = letterbox(frame, self.p.input_size)
        blob = self._cv2.dnn.blobFromImage(img, 1.0 / 255.0, swapRB=True)
        self.net.setInput(blob)
        out = self.net.forward()
        return decode_yolov8(out, lb, w, h, self.p.score_threshold, self.p.iou_threshold)


class HailoYoloDetector:
    """YOLO HEF from the Hailo model zoo (on-chip NMS output) on the Hailo-8 through HailoRT's Python API.
    TODO(hardware): untested without the AI HAT+; needs HailoRT (hailo_platform) on the Pi and /dev/hailo0."""

    name = "hailo"

    def __init__(self, p: DetectorParams) -> None:
        from hailo_platform import (  # type: ignore[import-not-found]
            HEF,
            ConfigureParams,
            FormatType,
            HailoStreamInterface,
            InferVStreams,
            InputVStreamParams,
            OutputVStreamParams,
            VDevice,
        )

        self.p = p
        self.hef = HEF(p.hailo_model)
        self.device = VDevice()
        params = ConfigureParams.create_from_hef(self.hef, interface=HailoStreamInterface.PCIe)
        self.network_group = self.device.configure(self.hef, params)[0]
        self.input_params = InputVStreamParams.make(self.network_group, format_type=FormatType.UINT8)
        self.output_params = OutputVStreamParams.make(self.network_group, format_type=FormatType.FLOAT32)
        self.input_name = self.hef.get_input_vstream_infos()[0].name
        self.output_name = self.hef.get_output_vstream_infos()[0].name
        self.size = int(self.hef.get_input_vstream_infos()[0].shape[0])
        self._activation = self.network_group.activate(self.network_group.create_params())
        self._activation.__enter__()
        self._pipeline = InferVStreams(self.network_group, self.input_params, self.output_params)
        self._pipeline.__enter__()

    def detect(self, frame: Frame) -> list[Box]:
        h, w = frame.shape[:2]
        img, _ = letterbox(frame[:, :, ::-1].copy(), self.size)  # BGR -> RGB
        result = self._pipeline.infer({self.input_name: np.expand_dims(img, 0)})
        per_class = result[self.output_name][0]
        return decode_hailo_nms(per_class, letterbox_params(w, h, self.size), w, h, self.p.score_threshold)


@dataclass
class Choice:
    detector: Any
    note: str  # why this backend (shown in the health report)


def make_detector(p: DetectorParams, mock_source: MockSource | None = None) -> Choice:
    """Best available backend: hailo (device + runtime + model) > cpu (model) > none; mock when requested."""
    if p.backend == "mock" and mock_source is not None:
        return Choice(MockDetector(mock_source), "simulated detections")
    if p.backend == "none":
        return Choice(NullDetector(), "detection disabled")
    reasons: list[str] = []
    if p.backend in ("auto", "hailo"):
        if not os.path.exists("/dev/hailo0"):
            reasons.append("no /dev/hailo0")
        elif not os.path.isfile(p.hailo_model):
            reasons.append(f"no Hailo model {p.hailo_model}")
        else:
            try:
                return Choice(HailoYoloDetector(p), f"Hailo-8, {os.path.basename(p.hailo_model)}")
            except Exception as exc:
                reasons.append(f"Hailo failed: {exc}")
    if p.backend in ("auto", "cpu"):
        if not os.path.isfile(p.cpu_model):
            reasons.append(f"no CPU model {p.cpu_model}")
        else:
            try:
                return Choice(CpuYoloDetector(p), f"CPU fallback, {os.path.basename(p.cpu_model)}"
                              + (f" ({'; '.join(reasons)})" if reasons else ""))
            except Exception as exc:
                reasons.append(f"CPU model failed: {exc}")
    return Choice(NullDetector(), "no detector: " + "; ".join(reasons))


def filter_classes(boxes: list[Box], classes: tuple[str, ...]) -> list[Box]:
    return [b for b in boxes if not classes or b.class_name in classes]


def timed(detector: Any, frame: Frame) -> tuple[list[Box], float]:
    t0 = time.monotonic()
    boxes = detector.detect(frame)
    return boxes, time.monotonic() - t0
