# agv_gazebo — Gazebo Harmonic simulation

A physics simulation of one FCS AGV running the **real robot software**: base driver, navigation and agent.

| Simulated by Gazebo | Running as on the AGV |
|---|---|
| Chassis, 4 casters, 2 steering joints, 2 wheel joints, RPLIDAR A2M12 (GPU LiDAR) | Base driver (`hardware:=gazebo`), EKF, SLAM / AMCL, Nav2 (MPPI Omni), collision monitor, agent + fleet API |

- **Base driver in Gazebo mode.** The base driver keeps its normal logic and the simulated Mega safety chain
  (handshake, contactor, 200 ms heartbeat watchdog, E-stop).
  - Steering set-points go to Gazebo joint position controllers, which follow the stepper rate profile.
  - Wheel speeds go to the wheel-joint velocity controllers, and only while the simulated contactor is closed.
  - Measured joint angles and velocities come back over `ros_gz_bridge`, so odometry sees real wheel motion
    (including slip).
- **Clock.** All nodes run on the simulation clock (`/clock`).
- **World.** `worlds/hall.sdf` is generated from `robot/agv_bringup/worlds/hall.yaml`, the same 30 × 20 m hall the
  fast 2D simulator uses:

  ```bash
  python -m agv_gazebo.world_gen ../../robot/agv_bringup/worlds/hall.yaml worlds/hall.sdf
  ```

## Run

From Windows (Docker Desktop):

```powershell
.\start.bat gazebo                            # Gazebo AGV + backend + desktop app
.\scripts\robot.ps1 sim-serve -Gazebo         # only the Gazebo AGV, fleet API on tcp/127.0.0.1:7448
.\scripts\robot.ps1 sim-agent -Gazebo         # end-to-end check over the fleet API
```

In the container:

```bash
ros2 launch agv_gazebo gazebo.launch.py zenoh_listen:=tcp/0.0.0.0:7448 data_dir:=/tmp/agv1
```

| Argument | Default | Meaning |
|---|---|---|
| `world` | worlds/hall.sdf | SDF world |
| `gui` | false | Also open the Gazebo GUI (needs a display; the FCS UI shows the AGV either way) |
| `agent` | true | Start agv_agent (fleet API) |
| `nav_mode` | auto | auto / slam / localization / odom_only |
| `data_dir` | /data | Agent data (maps, config store) |
| `zenoh_listen`, `zenoh_connect`, `zenoh_multicast` | | Fleet API endpoints |

Gazebo runs headless (`gz sim -s --headless-rendering`), with the GPU LiDAR rendered offscreen by Mesa. One AGV per
world (`agv_01`) for now; multi-AGV worlds come with Phase 2/3.

## Not simulated (yet)

- **Sonars:** the simulated Mega reports no echo. The real Mega's sonar stop is covered by the firmware tests.
- **IMU:** the gyro is derived from odometry.
- **Cameras.**
- **Battery drain.**

## Tests

`test/test_world_gen.py` checks three things:

- the committed world is up to date;
- the model matches the robot description (track, LiDAR frame and topic);
- every Gazebo plugin topic is bridged.
