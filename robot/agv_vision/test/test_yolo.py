import numpy as np
import pytest

from agv_vision.yolo import COCO_CLASSES, decode_hailo_nms, decode_yolov8, letterbox, letterbox_params, nms


def _raw(preds: list[tuple[float, float, float, float, int, float]], n_classes: int = 80, n: int = 50) -> np.ndarray:
    """Build a (1, 4 + C, N) YOLOv8 output with the given (cx, cy, w, h, class, score) rows, rest zero."""
    out = np.zeros((1, 4 + n_classes, n), dtype=np.float32)
    for i, (cx, cy, w, h, c, s) in enumerate(preds):
        out[0, :4, i] = (cx, cy, w, h)
        out[0, 4 + c, i] = s
    return out


def test_letterbox_maps_back_to_image() -> None:
    lb = letterbox_params(1280, 720, 640)
    assert lb.scale == pytest.approx(0.5) and lb.pad_x == 0 and lb.pad_y == pytest.approx(140)
    assert lb.to_image(320, 320) == pytest.approx((640, 360))
    img = np.zeros((720, 1280, 3), dtype=np.uint8)
    img[:, :, 2] = 255
    out, lb2 = letterbox(img, 640)
    assert out.shape == (640, 640, 3) and lb2 == lb
    assert out[0, 0, 2] == 114 and out[320, 320, 2] == 255  # padding vs image


def test_decode_yolov8_nms_and_coordinates() -> None:
    lb = letterbox_params(1280, 720, 640)
    # a person seen twice (overlapping) + a truck; network pixels; image = (net - pad) / 0.5
    raw = _raw([(320, 320, 100, 200, 0, 0.9), (322, 322, 100, 200, 0, 0.8), (500, 300, 80, 60, 7, 0.6),
                (100, 100, 20, 20, 2, 0.2)])
    boxes = decode_yolov8(raw, lb, 1280, 720, score_threshold=0.4)
    assert [b.class_name for b in boxes] == ["person", "truck"]  # duplicate suppressed, low score dropped
    p = boxes[0]
    assert (p.x, p.y, p.w, p.h) == pytest.approx((540, 160, 200, 400))
    assert p.score == pytest.approx(0.9)
    assert decode_yolov8(_raw([]), lb, 1280, 720) == []
    with pytest.raises(ValueError):
        decode_yolov8(np.zeros((3, 4)), lb, 1280, 720)


def test_nms_keeps_separate_boxes() -> None:
    boxes = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]], dtype=np.float32)
    assert nms(boxes, np.array([0.9, 0.8, 0.7], dtype=np.float32), 0.5) == [0, 2]


def test_decode_hailo_nms_format() -> None:
    lb = letterbox_params(1280, 720, 640)
    per_class = [np.zeros((0, 5), dtype=np.float32) for _ in COCO_CLASSES]
    per_class[0] = np.array([[0.25, 0.25, 0.75, 0.75, 0.88], [0.1, 0.1, 0.2, 0.2, 0.1]], dtype=np.float32)
    boxes = decode_hailo_nms(per_class, lb, 1280, 720, score_threshold=0.4)
    assert len(boxes) == 1 and boxes[0].class_name == "person"
    # network box (160, 160)-(480, 480) -> image x (320..960), y ((160-140)*2 .. (480-140)*2) = (40..680)
    assert (boxes[0].x, boxes[0].y, boxes[0].w, boxes[0].h) == pytest.approx((320, 40, 640, 640))
