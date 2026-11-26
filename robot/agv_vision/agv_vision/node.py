"""ROS 2 node `vision`: cameras -> object detection -> vision_msgs/Detection2DArray, plus on-demand WebRTC video.

Per camera (default front + rear), in its own thread:
  capture (V4L2 MJPEG / GStreamer / synthetic in sim) -> detector at `infer_hz` -> camera_<name>/detections
  and, only while requested, frames -> ffmpeg -> MediaMTX (rtsp://127.0.0.1:8554/<agv>_<camera>, WHEP on :8889).
Services: camera_<name>/stream (std_srvs/SetBool: true = start / keepalive, false = stop).
Publishes vision/health (agv_interfaces/HealthReport) at 1 Hz: frame rate per camera, detector backend and why.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any

import rclpy
from rclpy.node import Node
from std_srvs.srv import SetBool
from vision_msgs.msg import Detection2D, Detection2DArray, ObjectHypothesisWithPose

from agv_interfaces.msg import HealthCheck, HealthReport

from .detectors import DetectorParams, filter_classes, make_detector, timed
from .sources import CameraParams, MockSource, open_source
from .stream import StreamParams, StreamPublisher

STALE_FRAME_S = 2.0
REOPEN_DELAY_S = 3.0


class CameraWorker:
    def __init__(self, node: VisionNode, cam: CameraParams, det: DetectorParams, stream: StreamParams,
                 mock: bool, infer_hz: float) -> None:
        self.node, self.cam, self.det_p, self.mock, self.infer_hz = node, cam, det, mock, infer_hz
        self.pub = node.create_publisher(Detection2DArray, f"camera_{cam.name}/detections", 10)
        self.stream = StreamPublisher(stream)
        node.create_service(SetBool, f"camera_{cam.name}/stream", self._on_stream)
        self.source: Any = None
        self.detector: Any = None
        self.detector_note = ""
        self.frames = 0
        self.last_frame = -math.inf
        self.last_infer_s = 0.0
        self.error = ""
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name=f"camera_{cam.name}", daemon=True)

    def _on_stream(self, req: SetBool.Request, res: SetBool.Response) -> SetBool.Response:
        if req.data:
            if time.monotonic() - self.last_frame > STALE_FRAME_S:
                res.success, res.message = False, f"camera {self.cam.name} has no frames ({self.error or 'starting'})"
                return res
            self.stream.request()
            res.success, res.message = True, self.stream.p.path
        else:
            self.stream.stop()
            res.success, res.message = True, "stopped"
        return res

    def _open(self) -> bool:
        try:
            self.source = open_source(self.cam, self.mock)
        except OSError as exc:
            self.error = str(exc)
            return False
        if self.detector is None:
            choice = make_detector(self.det_p, self.source if isinstance(self.source, MockSource) else None)
            self.detector, self.detector_note = choice.detector, choice.note
            self.node.get_logger().info(f"camera {self.cam.name}: detector {self.detector.name} ({choice.note})")
        self.error = ""
        return True

    def _run(self) -> None:
        period = 1.0 / self.infer_hz
        next_infer = 0.0
        frame_period = 1.0 / self.cam.fps
        while not self._stop.is_set():
            if self.source is None and not self._open():
                self._stop.wait(REOPEN_DELAY_S)
                continue
            t0 = time.monotonic()
            ok, frame = self.source.read()
            if not ok or frame is None:
                self.error = "read failed"
                self.source.close()
                self.source = None
                continue
            self.frames += 1
            self.last_frame = time.monotonic()
            self.stream.push(frame)
            if self.last_frame >= next_infer:
                next_infer = self.last_frame + period
                boxes, self.last_infer_s = timed(self.detector, frame)
                self._publish(filter_classes(boxes, self.det_p.classes), frame.shape[1], frame.shape[0])
            if self.mock:  # real cameras pace themselves; the synthetic one must not spin
                self._stop.wait(max(0.0, frame_period - (time.monotonic() - t0)))

    def _publish(self, boxes: list[Any], width: int, height: int) -> None:
        msg = Detection2DArray()
        msg.header.stamp = self.node.get_clock().now().to_msg()
        msg.header.frame_id = f"camera_{self.cam.name}_optical_frame"
        for b in boxes:
            d = Detection2D()
            d.header = msg.header
            d.bbox.center.position.x = b.x + b.w / 2.0
            d.bbox.center.position.y = b.y + b.h / 2.0
            d.bbox.size_x, d.bbox.size_y = b.w, b.h
            hyp = ObjectHypothesisWithPose()
            hyp.hypothesis.class_id = b.class_name
            hyp.hypothesis.score = float(b.score)
            d.results.append(hyp)
            msg.detections.append(d)
        self.pub.publish(msg)

    def stop(self) -> None:
        self._stop.set()
        self.thread.join(timeout=3.0)
        self.stream.stop()
        if self.source is not None:
            self.source.close()


class VisionNode(Node):
    def __init__(self) -> None:
        super().__init__("vision")
        d = {
            "agv_id": 1, "mock": False, "cameras": ["front", "rear"],
            "devices": ["/dev/video0", "/dev/video2"],  # TODO(hardware): udev names for the two C260 webcams
            "width": 1280, "height": 720, "fps": 15.0, "infer_hz": 10.0,
            "detector": "auto", "hailo_model": "/data/models/yolov8s.hef", "cpu_model": "/data/models/yolov8n.onnx",
            "score_threshold": 0.45,
            # COCO names; a site-trained model may add e.g. "forklift" or "pallet"
            "classes": ["person", "bicycle", "car", "motorcycle", "truck"],
            "rtsp_base": "rtsp://127.0.0.1:8554", "bitrate_kbps": 1500, "stream_idle_timeout_s": 20.0,
        }
        p = {k: self.declare_parameter(k, v).value for k, v in d.items()}
        if len(p["devices"]) < len(p["cameras"]):
            raise ValueError("one device per camera")
        if not 0.5 <= p["infer_hz"] <= 30.0:
            raise ValueError("infer_hz must be in [0.5, 30]")
        backend = "mock" if p["mock"] else p["detector"]
        det = DetectorParams(backend=backend, hailo_model=p["hailo_model"], cpu_model=p["cpu_model"],
                             score_threshold=p["score_threshold"], classes=tuple(c for c in p["classes"] if c))
        self.agv_id = int(p["agv_id"])
        self.workers: list[CameraWorker] = []
        for name, device in zip(p["cameras"], p["devices"], strict=False):
            cam = CameraParams(name, device, int(p["width"]), int(p["height"]), float(p["fps"]))
            stream = StreamParams(p["rtsp_base"], f"agv_{self.agv_id:02d}_{name}", cam.width, cam.height, cam.fps,
                                  int(p["bitrate_kbps"]), float(p["stream_idle_timeout_s"]))
            self.workers.append(CameraWorker(self, cam, det, stream, bool(p["mock"]), float(p["infer_hz"])))
        self.pub_health = self.create_publisher(HealthReport, "vision/health", 10)
        self._frames_prev = {w.cam.name: 0 for w in self.workers}
        for w in self.workers:
            w.thread.start()
        self.create_timer(1.0, self._health)

    def _health(self) -> None:
        now = time.monotonic()
        report = HealthReport()
        report.header.stamp = self.get_clock().now().to_msg()
        report.agv_id = self.agv_id
        for w in self.workers:
            fps = float(w.frames - self._frames_prev[w.cam.name])
            self._frames_prev[w.cam.name] = w.frames
            ok = now - w.last_frame <= STALE_FRAME_S
            report.checks.append(HealthCheck(
                name=f"camera_{w.cam.name}", level=HealthCheck.OK if ok else HealthCheck.ERROR,
                message=(f"{fps:.0f} fps" + (", streaming" if w.stream.active else "")) if ok
                else (w.error or "no frames"), value=fps))
            if w.detector is not None:
                level = HealthCheck.OK if w.detector.name in ("hailo", "mock") else HealthCheck.WARN
                report.checks.append(HealthCheck(
                    name=f"detector_{w.cam.name}", level=level, message=f"{w.detector.name}: {w.detector_note}",
                    value=float(w.last_infer_s * 1000.0)))
        self.pub_health.publish(report)

    def destroy_node(self) -> None:
        for w in self.workers:
            w.stop()
        super().destroy_node()


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = VisionNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
