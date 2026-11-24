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

**Build / test (from Windows):** `docker compose -f robot/docker/compose.yaml run --rm dev` then
`colcon build && colcon test` (set up in P0.5).
