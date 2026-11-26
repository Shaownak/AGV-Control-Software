import sys
from pathlib import Path

import pytest

from agv_vision.detectors import DetectorParams, MockDetector, filter_classes, make_detector
from agv_vision.sources import CameraParams, MockSource
from agv_vision.stream import StreamParams, StreamPublisher, ffmpeg_command


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_mock_source_and_detector_agree() -> None:
    clk = Clock()
    src = MockSource(CameraParams("front", width=640, height=360), clock=clk)
    ok, frame = src.read()
    assert ok and frame is not None and frame.shape == (360, 640, 3)
    boxes = MockDetector(src).detect(frame)
    assert {b.class_name for b in boxes} == {"person", "truck"}
    person = next(b for b in boxes if b.class_name == "person")
    clk.t = 3.0
    src.read()
    moved = next(b for b in MockDetector(src).detect(frame) if b.class_name == "person")
    assert moved.x != person.x  # the person walks
    assert [b.class_name for b in filter_classes(boxes, ("person",))] == ["person"]


def test_make_detector_falls_back_and_explains(tmp_path: Path) -> None:
    p = DetectorParams(hailo_model=str(tmp_path / "none.hef"), cpu_model=str(tmp_path / "none.onnx"))
    choice = make_detector(p)
    assert choice.detector.name == "none" and "no CPU model" in choice.note
    src = MockSource(CameraParams("rear", width=320, height=240))
    assert make_detector(DetectorParams(backend="mock"), src).detector.name == "mock"
    with pytest.raises(ValueError):
        DetectorParams(input_size=600)


def test_stream_publisher_on_demand_and_idle_stop(tmp_path: Path) -> None:
    clk = Clock()
    out = tmp_path / "frames.bin"
    # stand-in for ffmpeg: copy stdin to a file
    script = f"import sys, shutil; shutil.copyfileobj(sys.stdin.buffer, open(r'{out}', 'wb'))"
    p = StreamParams(width=32, height=16, idle_timeout_s=5.0)
    pub = StreamPublisher(p, clock=clk, command=lambda _p: [sys.executable, "-c", script])
    src = MockSource(CameraParams("front", width=160, height=120), clock=clk)
    import numpy as np

    frame = np.zeros((16, 32, 3), dtype=np.uint8)
    pub.push(frame)
    assert pub.proc is None  # nobody asked: nothing is encoded
    pub.request()
    for _ in range(3):
        pub.push(frame)
    assert pub.frames_sent == 3 and pub.active
    pub.push(src.read()[1])  # wrong size: skipped
    clk.t = 10.0  # no keepalive for longer than idle_timeout_s
    pub.push(frame)
    assert pub.proc is None
    assert out.stat().st_size == 3 * 32 * 16 * 3


def test_ffmpeg_command_low_latency() -> None:
    cmd = ffmpeg_command(StreamParams(path="agv_02_rear", fps=15))
    assert cmd[-1] == "rtsp://127.0.0.1:8554/agv_02_rear"
    assert "zerolatency" in cmd and cmd[cmd.index("-g") + 1] == "15" and "-bf" in cmd
