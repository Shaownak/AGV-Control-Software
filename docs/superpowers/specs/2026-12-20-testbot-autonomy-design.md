# Test bot: autonomous driving and auto mapping (design, approved 2026-12-20)

**Why:** the user wants to try routes and mapping on the small skid-steer bot (no encoders, IMU silent, RPLIDAR A2M12,
no bumper, no sonar) before the real AGVs exist.

**Approaches**
- LiDAR scan matching as odometry (chosen): no new hardware; weak in featureless corridors.
- Encoders first: better, needs motors, wiring and firmware. Possible later.
- Commanded speed as odometry (today): drifts too much, skid turns slip 20-50 %.
Package choice: rf2o / ros2_laser_scan_matcher are not released for Jazzy; rtabmap_odom pulls in PCL/VTK. A small
numpy point-to-line ICP is enough for one 2D LiDAR and is tested on Windows.

**Design**
- `agv_navigation/scan_odometry.py` + node: `odom_scan` (pose + twist) and `odom_scan_ok`. Commanded odometry is only the
  first guess. The test bot's EKF uses `odom_scan` instead of wheels and IMU.
- `nav2_testbot.yaml` is laid over `nav2.yaml`: differential AMCL, Regulated Pure Pursuit (turns on the spot), 0.15 m/s,
  0.5 rad/s, no sonars, no docking, never plans through unexplored space. Footprint from launch arguments.
- `agv_agent/explore.py`: frontier exploration. `start_mapping {auto: true}`; nearest worthwhile edge of unexplored
  floor, until none is left. Status: `auto_map`, `auto_map_note`.
- App: "Auto map" with a safety confirmation, stop button, progress.

**Safety**
- Autonomy is off by default on the test bot (`autonomy:=true` per robot turns it on).
- Collision monitor: LiDAR stop zone, time-to-collision approach limit, slow zone; silent LiDAR = stop.
- Auto mapping stops, and never resumes by itself, on: any stop, E-stop or fault, motion disabled, scan matching lost
  for 2 s, no app connected for 5 s, PC silent for 5 s, 5 failed goals in a row, 30 min.
- Any autonomous driving stops when scan matching is lost for 2 s.
- Not covered: stairs, low or high obstacles, cables. Attended use only, flat room, hand at the motor switch.

**Non-goals:** unattended use, docking, traffic with other AGVs, elevators or ramps.

**Order:** simulation, then wheel test on a box (user), hand-driven map (user), then autonomy on the floor (attended).
