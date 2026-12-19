# agv_bringup

Starts the whole stack for one AGV in `/agv_<id>/`:

- robot description (`urdf/agv.urdf.xacro`) via robot_state_publisher;
- `agv_base_driver`;
- the RPLIDAR A2M12 driver (`rplidar_ros`, 256000 baud, `laser` frame);
- `agv_navigation`.

It also contains `sim_scan`, a headless 2D LiDAR simulator for tests without Gazebo. sim_scan raycasts a
wall-segment world (`worlds/hall.yaml`) from the mock base driver's odometry, which is exact in mock mode and so
doubles as ground truth.

## Run

```bash
# On the AGV
ros2 launch agv_bringup agv.launch.py agv_id:=3 nav_mode:=localization map:=/data/maps/hall.yaml
# Headless simulation: mock Mega + hub motors, simulated LiDAR, SLAM
ros2 launch agv_bringup agv.launch.py sim:=true nav_mode:=slam
```

| Argument | Default | Meaning |
|---|---|---|
| `agv_id` | 1 | Namespace `/agv_<id>` |
| `sim` | false | Mock hardware + `sim_scan` instead of the RPLIDAR |
| `world` | worlds/hall.yaml | Sim world |
| `nav_mode` | localization | `slam`, `localization` or `odom_only` |
| `map` | "" | Map YAML for localization |
| `base_params` | agv_base_driver config | Per-robot base driver parameters |
| `lidar` | (empty) | RPLIDAR fitted: empty = true for `agv`, false for `testbot` |
| `lidar_baud` | 256000 | 256000 = A2M12, 115200 = A2M8 |
| `lidar_port` | /dev/agv_lidar | udev symlink created by the Pi setup |
| `track_m`, `lidar_x_m`, `lidar_y_m`, `lidar_z_m`, `lidar_yaw_rad` | (base driver file), 0, 0, 0.32, π | Mounting (`TODO(hardware)`) |

## Frames

| Frame | Where | Notes |
|---|---|---|
| `base_link` | Chassis centre on the floor | x forward |
| `laser` | LiDAR | Yaw π by default, because the A2's zero points to the cable side |
| `imu_link` | IMU | |
| `sonar_0..7_link` | Chassis edge | Yaws equal the Mega's `sonar_angle_cdeg_*` defaults (a test checks this) |
| `camera_front/rear_link` and `_optical_frame` | Cameras | |

The steering modules are fixed joints; their measured angles are in `steering_state`.

`TODO(hardware)`: measure all mounting positions and pass them as launch arguments or per-robot parameters. The agent's
config store will provide these per robot (P1.4).

## lidar_guard

Runs next to the real LiDAR driver. `rplidar_ros` waits forever on a dead serial port after a USB drop; when scans stop,
this node ends the driver and the launch file starts it again (back in about 10 s). LIDAR-FAIL still blocks motion
meanwhile, and nothing resumes by itself.

| Parameter | Default | Meaning |
|---|---|---|
| `timeout_s` | 3 | No scan for this long: end the driver (SIGTERM) |
| `start_grace_s` | 15 | A new driver may take this long until its first scan |
| `kill_after_s` | 5 | Still running this long after SIGTERM: SIGKILL |
| `check_period_s` | 0.5 | How often it checks |

On the Pi, extra launch arguments for one robot (e.g. the measured `lidar_x_m:=0.11`) go into
`/var/lib/fcs/config/launch_args`, one per line; the file survives reinstalls.

## sim_scan parameters

| Parameter | Default | Meaning |
|---|---|---|
| `world_file` | (required) | World YAML |
| `rate_hz` | 10 | Scan rate |
| `beams` | 720 | Beams per scan |
| `range_min_m` / `range_max_m` | 0.2 / 12 | Range limits |
| `noise_std_m` | 0.01 | Range noise (standard deviation) |
| `laser_pose` | [0, 0, π] | LiDAR position (x, y, yaw) in `base_link` |
| `frame_id` | laser | Frame of the published scan |

## Stored calibration (P3.6)

`agv_bringup/tuning.py`: at start, `agv.launch.py` reads the parameter set the agent stored
(`<data_dir>/config/params/tuning.msgpack`) and passes the explicitly set values as URDF arguments (LiDAR mounting,
track) and base driver parameters (incl. `mega.*` keys). Simulation-only launch arguments for the wizards:
`sim_encoder_scale`, `sim_gyro_bias_rad_s`, `sim_lidar_yaw_error_rad` (the simulated LiDAR sits at the launch
arguments plus this error; the URDF holds the calibrated belief).
