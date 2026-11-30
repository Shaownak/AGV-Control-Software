# agv_vision

The AGV's cameras: object detection on the AGV, so the AGV can act on it, plus live video for the PC that runs
only while someone is watching.

```
2 x Rapoo C260 (UVC, MJPEG 1280x720 @ 15 fps)
  └─ capture thread per camera ─┬─ detector @ infer_hz ─▶ camera_<name>/detections (vision_msgs/Detection2DArray)
                                └─ only while requested: ffmpeg H.264 ─▶ MediaMTX ─▶ WebRTC (WHEP) to the PC
```

| Module | Purpose |
|---|---|
| `sources.py` | Frame sources: `OpenCvSource` (V4L2 MJPEG or a GStreamer pipeline) and `MockSource` (a synthetic scene with a walking person and a truck, plus ground truth) |
| `yolo.py` | Letterbox, YOLOv8/YOLO11 output decoding, class-wise NMS, Hailo on-chip-NMS output format (numpy only, unit-tested) |
| `detectors.py` | `HailoYoloDetector` (Hailo-8, HEF), `CpuYoloDetector` (ONNX through OpenCV DNN), `MockDetector`, `NullDetector`. `make_detector` picks the best available one and records why. |
| `stream.py` | `StreamPublisher`: ffmpeg (libx264 ultrafast/zerolatency; the Pi 5 has no hardware encoder) → RTSP into the local MediaMTX. Stops itself after `stream_idle_timeout_s` without a request. |
| `node.py` | ROS node `vision`: one worker per camera, the `camera_<name>/stream` service, and `vision/health` |

**Detector selection** (`detector:=auto`):

1. Hailo-8, if `/dev/hailo0`, HailoRT and the HEF are all present.
2. Otherwise the CPU fallback, if the ONNX model is present.
3. Otherwise no detection.

`vision/health` says which backend runs and why. The agent raises `HAILO-FAIL` when it expected the Hailo and
`CAMERA-FAIL` when a camera delivers no frames. Cameras never stop the robot.

**Video:**

1. The PC sends a `VideoRequest` (start / keepalive / stop) to the agent.
2. The agent calls `camera_<name>/stream` and answers with `http://<agv>:8889/agv_<id>_<camera>/whep`.
3. The stream stops 15 s after the last keepalive.

The vision node also stops on its own after 20 s with no request, in case the agent is gone.

## Models (not included)

Put them on the AGV's data volume:

- `/data/models/yolov8s.hef`: a Hailo-8 build, e.g. from the Hailo model zoo or the Dataflow Compiler.
- `/data/models/yolov8n.onnx`: for the CPU fallback.

`TODO(hardware/licence)`: choose the model and check its licence. Ultralytics YOLOv8/YOLO11 weights are AGPL-3.0.

## Run

```bash
ros2 launch agv_vision vision.launch.py agv_id:=3                 # on the AGV (started by agv_bringup)
ros2 launch agv_vision vision.launch.py agv_id:=1 mock:=true      # synthetic cameras + simulated detections
```

| Parameter | Default | Meaning |
|---|---|---|
| `cameras` / `devices` | [front, rear] / [/dev/video0, /dev/video2] | `TODO(hardware)`: udev names |
| `width`, `height`, `fps` | 1280, 720, 15 | Capture size and rate |
| `infer_hz` | 10 | Detections per second per camera |
| `detector` | auto | auto / hailo / cpu / none (`mock:=true` → mock) |
| `hailo_model`, `cpu_model` | /data/models/... | Model files |
| `score_threshold` | 0.45 | |
| `classes` | person, bicycle, car, motorcycle, truck | Reported classes (COCO names) |
| `bitrate_kbps` | 1500 | H.264 bitrate |
| `stream_idle_timeout_s` | 20 | Self-stop without a request |

MediaMTX config: `config/mediamtx.yml`. It serves WHEP on :8889 and WebRTC media on UDP :8189. RTSP is local only.

## Tests

`.\scripts\test.ps1 -Only robot` runs these on Windows:

- YOLO decoding and NMS;
- the Hailo output format;
- the mock pipeline;
- the on-demand publisher.

`.\scripts\robot.ps1 sim-agent` runs the end-to-end check: video requested over the fleet API, then checks that
H.264 is published to MediaMTX, that detections arrive, and that the stream stops without a keepalive.

## Camera intrinsics calibration (P3.6)

`camera_calib.py` (OpenCV): checkerboard corner detection per capture (a view must move the board by >= 20 px),
then `calibrateCamera` (fx, fy, cx, cy, k1, k2). Services per camera (std_srvs/Trigger, JSON in the message):
`camera_<name>/calib_capture`, `calib_solve`, `calib_reset`. Parameters: `calib_board_cols` 9, `calib_board_rows` 6
(inner corners), `calib_square_m` 0.025, `calib_min_views` 8; with mock cameras every capture renders a synthetic
board view seen with `mock_fx_px` (1000).
