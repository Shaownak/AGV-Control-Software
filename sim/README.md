# sim — simulation

- `fake_agv/` — pure-Python simulator of N swerve AGVs speaking the **fleet API** over Zenoh. Runs
  natively on Windows; used for backend and UI development and fleet-level tests. (P0.4)
- `gazebo/` — Gazebo Harmonic world and swerve AGV model for ROS 2 navigation / traffic / overtaking tests;
  runs in the robot Docker dev container. (Phase 1/3)
- `scenarios/` — scripted scenario tests (intersection, overtaking, queueing, breakdown, person). (P3.7)
