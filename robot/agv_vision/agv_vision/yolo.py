"""YOLO pre/post-processing (numpy only, no ROS, no inference runtime): letterbox, YOLOv8/YOLO11 output decoding,
non-maximum suppression, and the Hailo on-chip-NMS output format. Boxes come out in original-image pixels,
top-left origin (fleet API DetectionsMsg convention).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float32]

COCO_CLASSES: tuple[str, ...] = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
    "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
    "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard",
    "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard", "cell phone",
    "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush",
)
LETTERBOX_FILL = 114


@dataclass(frozen=True)
class Box:
    class_id: int
    class_name: str
    score: float
    x: float  # top-left, original image pixels
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class Letterbox:
    """Mapping between the original image and the square network input."""

    scale: float
    pad_x: float
    pad_y: float
    size: int

    def to_image(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.pad_x) / self.scale, (y - self.pad_y) / self.scale


def letterbox_params(width: int, height: int, size: int) -> Letterbox:
    scale = min(size / width, size / height)
    return Letterbox(scale, (size - width * scale) / 2.0, (size - height * scale) / 2.0, size)


def letterbox(image: npt.NDArray[np.uint8], size: int) -> tuple[npt.NDArray[np.uint8], Letterbox]:
    """Resize keeping the aspect ratio and pad to size x size (nearest-neighbour index resize: no OpenCV needed)."""
    h, w = image.shape[:2]
    lb = letterbox_params(w, h, size)
    nw, nh = max(1, round(w * lb.scale)), max(1, round(h * lb.scale))
    ys = np.minimum((np.arange(nh) / lb.scale).astype(int), h - 1)
    xs = np.minimum((np.arange(nw) / lb.scale).astype(int), w - 1)
    out = np.full((size, size, image.shape[2]), LETTERBOX_FILL, dtype=np.uint8)
    top, left = round(lb.pad_y - 0.1), round(lb.pad_x - 0.1)
    out[top:top + nh, left:left + nw] = image[ys][:, xs]
    return out, lb


def iou(a: FloatArray, b: FloatArray) -> FloatArray:
    """IoU of one box a (x1, y1, x2, y2) against boxes b (N, 4)."""
    x1, y1 = np.maximum(a[0], b[:, 0]), np.maximum(a[1], b[:, 1])
    x2, y2 = np.minimum(a[2], b[:, 2]), np.minimum(a[3], b[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return np.asarray(inter / np.maximum(area_a + area_b - inter, 1e-9), dtype=np.float32)


def nms(boxes_xyxy: FloatArray, scores: FloatArray, iou_threshold: float) -> list[int]:
    order = list(np.argsort(-scores))
    keep: list[int] = []
    while order:
        i = order.pop(0)
        keep.append(int(i))
        if not order:
            break
        rest = np.asarray(order)
        overlaps = iou(boxes_xyxy[i], boxes_xyxy[rest])
        order = [int(j) for j, o in zip(rest, overlaps, strict=True) if o <= iou_threshold]
    return keep


def decode_yolov8(output: FloatArray, lb: Letterbox, image_w: int, image_h: int, score_threshold: float = 0.4,
                  iou_threshold: float = 0.5, classes: tuple[str, ...] = COCO_CLASSES,
                  max_detections: int = 100) -> list[Box]:
    """Decode a raw YOLOv8/YOLO11 head output, shape (1, 4 + C, N) or (4 + C, N): cx, cy, w, h in network-input
    pixels followed by C class scores (already sigmoid). Class-wise NMS."""
    out = np.asarray(output, dtype=np.float32)
    if out.ndim == 3:
        out = out[0]
    if out.ndim != 2 or out.shape[0] < 5:
        raise ValueError(f"unexpected YOLO output shape {output.shape}")
    pred = out.T  # (N, 4 + C)
    class_scores = pred[:, 4:]
    cls = class_scores.argmax(axis=1)
    score = class_scores[np.arange(len(pred)), cls]
    mask = score >= score_threshold
    if not mask.any():
        return []
    pred, cls, score = pred[mask], cls[mask], score[mask]
    cx, cy, w, h = pred[:, 0], pred[:, 1], pred[:, 2], pred[:, 3]
    xyxy = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1).astype(np.float32)
    result: list[Box] = []
    for c in np.unique(cls):
        idx = np.where(cls == c)[0]
        for k in nms(xyxy[idx], score[idx], iou_threshold):
            j = idx[k]
            result.append(_to_box(int(c), float(score[j]), xyxy[j], lb, image_w, image_h, classes))
    result.sort(key=lambda b: -b.score)
    return result[:max_detections]


def decode_hailo_nms(per_class: list[FloatArray], lb: Letterbox, image_w: int, image_h: int,
                     score_threshold: float = 0.4, classes: tuple[str, ...] = COCO_CLASSES) -> list[Box]:
    """Decode the Hailo model-zoo YOLO output with on-chip NMS: one array per class of rows
    (y_min, x_min, y_max, x_max, score), coordinates normalised to the network input (0..1)."""
    result: list[Box] = []
    size = float(lb.size)
    for c, rows in enumerate(per_class):
        for y0, x0, y1, x1, s in np.asarray(rows, dtype=np.float32).reshape(-1, 5):
            if s >= score_threshold:
                xyxy = np.array([x0 * size, y0 * size, x1 * size, y1 * size], dtype=np.float32)
                result.append(_to_box(c, float(s), xyxy, lb, image_w, image_h, classes))
    result.sort(key=lambda b: -b.score)
    return result


def _to_box(c: int, score: float, xyxy: FloatArray, lb: Letterbox, image_w: int, image_h: int,
            classes: tuple[str, ...]) -> Box:
    x1, y1 = lb.to_image(float(xyxy[0]), float(xyxy[1]))
    x2, y2 = lb.to_image(float(xyxy[2]), float(xyxy[3]))
    x1, x2 = max(0.0, min(float(image_w), x1)), max(0.0, min(float(image_w), x2))
    y1, y2 = max(0.0, min(float(image_h), y1)), max(0.0, min(float(image_h), y2))
    name = classes[c] if 0 <= c < len(classes) else f"class_{c}"
    return Box(c, name, score, x1, y1, x2 - x1, y2 - y1)
