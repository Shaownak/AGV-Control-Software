# robot — ROS 2 Jazzy workspace for the AGV

Built and tested **only inside the Docker dev container** (or WSL2 Ubuntu 24.04), never on Windows directly.

| Package | Purpose |
|---|---|
| `agv_interfaces` | msgs / srvs / actions used on the robot and between robots |
| `agv_base_driver` | swerve IK/FK, steering-rate limiting, `HubMotorBus` (RS485) + mock, Arduino link, odometry, cmd timeouts |
| `agv_agent` | registration, heartbeat, health, self-test, state machine, config store, log sync, **ROS <-> fleet API (Zenoh) bridge** |
| `agv_navigation` | Nav2 (MPPI Omni), slam_toolbox, AMCL, EKF, collision monitor, sonar range layer configs |
| `agv_route` | route graph, mission runner, behaviour-tree nodes |
| `agv_traffic` | peer broadcast, zone-lock leases, following, overtaking, no-passing queue |
| `agv_vision` | dual-camera capture, Hailo YOLO (CPU fallback), detections, MediaMTX WebRTC |
| `agv_bringup` | launch files, per-robot params |
| `docker/` | dev container (amd64) and Pi image (arm64, buildx) |

**Build / test (from Windows):**
- `.\scripts\robot.ps1 test` — colcon build + test in the dev container
- `.\scripts\robot.ps1 sim-nav` — full stack headless (mock hardware, sim LiDAR, SLAM, Nav2), drives goals
- `.\scripts\robot.ps1 sim-agent` — agent end to end over the fleet API (SLAM, goals, teleop, map save, STOP ALL)
- `.\scripts\robot.ps1 sim-serve` — one simulated AGV for the Windows backend / UI on tcp/127.0.0.1:7448
- `.\scripts\robot.ps1 pi-image` — arm64 runtime image for the Pi (`docker/pi.Dockerfile`, run with `docker/pi.compose.yaml`)
- `.\scripts\test.ps1 -Only robot` — ROS-free logic on Windows (ruff, mypy, pytest)
