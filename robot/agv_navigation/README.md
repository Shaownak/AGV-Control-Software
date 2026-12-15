# agv_navigation

Localization and navigation configuration for one AGV, running in `/agv_<id>/` with namespaced TF
(`/agv_<id>/tf`):

- **robot_localization EKF:** fuses wheel odometry (vx, vy, wz) and the gyro, and publishes `odom → base_link`.
- **slam_toolbox:** online async mapping, at the same 0.05 m resolution as the PC map format.
- **AMCL:** `OmniMotionModel`, plus map_server.
- **Nav2:**
  - controller: MPPI in the `Omni` motion model;
  - planner: NavFn (A\*);
  - smoother, behaviours and the velocity smoother;
  - sonar range layer (`RangeSensorLayer`, all 8 sonars) in the local costmap.
- **Collision monitor:** a stop zone (footprint + 10 cm) and a slow zone, fed by the LiDAR and the 8 sonars.

The command chain is: `controller_server` / `behavior_server` → `cmd_vel_nav` → `velocity_smoother` → `cmd_vel_smoothed` →
`collision_monitor` → `cmd_vel` → `agv_base_driver`. The base driver zeroes the wheels if `cmd_vel` is older than
500 ms. Manual driving (`cmd_vel_teleop`) goes straight to the base driver; the Mega's sonar and bumper stops
still apply.

## Run

```bash
ros2 launch agv_navigation navigation.launch.py agv_id:=1 mode:=slam
ros2 launch agv_navigation navigation.launch.py agv_id:=1 mode:=localization map:=/data/maps/hall.yaml
ros2 launch agv_navigation navigation.launch.py agv_id:=1 mode:=odom_only
```

Usually this is started through `agv_bringup/agv.launch.py`.

| Argument | Default | Meaning |
|---|---|---|
| `agv_id` | 1 | Namespace `/agv_<id>` (1..999) |
| `mode` | localization | `slam`, `localization` or `odom_only` |
| `nav2` | true | false = mapping or localization only, no autonomous driving (test bot) |
| `map` | "" | Map YAML (required for `localization`) |
| `use_sim_time` | false | |
| `autostart` | true | Lifecycle managers activate the nodes |
| `log_level` | info | |

## Docking (P3.4)

- The `docking_server` (opennav_docking, SimpleChargingDock) is in the Nav2 lifecycle. Its `cmd_vel` goes through the velocity smoother and the collision monitor, and it detects charging from `battery`.
- `dock_marker` (`agv_navigation/dock_marker.py` + `_node.py`) finds the dock's flat marker plate in the LiDAR scan and publishes `detected_dock_pose`. It looks ahead of the base through TF, since the LiDAR is mounted turned.
- `agv_agent` calls `dock_robot` from the staging pose (`navigate_to_staging_pose = false`) and `undock_robot`.
- `test_config.py` keeps the staging offset equal to agv_route's `dock_staging_m`. It also checks that the plate stays beyond the sonar stop distance and the collision-monitor stop zone.

## Parameters

The configs are in `config/`: `nav2.yaml`, `ekf.yaml` and `slam_toolbox.yaml`.

- Each file is written for one robot without a namespace.
- `agv_navigation/params.py` nests it under the namespace. It also turns the `<robot_namespace>` placeholder into the namespace, for topics that costmap plugins subscribe to.
- Speed and acceleration limits stay at or below `fleet_api.limits` (0.5 m/s, 0.44 m/s², 1 rad/s). `test/test_config.py` checks this, so a config edit that raises a limit fails CI.

`TODO(hardware)`: tune AMCL noise, the MPPI critics and the EKF covariances on the real AGV.

## Tests

On Windows, without ROS: `.\scripts\test.ps1 -Only robot`. In the container: `.\scripts\robot.ps1 test`.
