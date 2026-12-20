# agv_agent

The AGV's agent. It connects the robot's ROS graph to the PC through the ROS-free fleet API (Zenoh + MessagePack,
[docs/fleet_api.md](../../docs/fleet_api.md)). It runs on every AGV in `/agv_<2-digit id>/` and keeps working
when the PC is off.

| Module | Purpose |
|---|---|
| `core.py` | State machine (BOOTING → HOMING → IDLE …), commands, alarms, status and health. Same command semantics as `sim/fake_agv`. Missions and goto_node run through `agv_route` (MissionRunner) along the route graph's lanes; traffic with the other AGVs through `agv_traffic` (PeerTraffic, site roster from the config store or the `roster` param). |
| `calibration.py` | Calibration wizards (IMU bias, odometry, LiDAR mounting, steering zero, motor step, camera intrinsics) run inside manual control; propose parameter values (docs/tuning.md) |
| `config_store.py` | Persistent store for maps, route graphs, missions and params: versions, checksums, rollback with `force`, atomic writes |
| `bridge.py` | Zenoh side: publications (status 10 Hz, scan 5 Hz, sonar 4 Hz, info/path/health 1 Hz, alarms, events, logs), queryables `cmd` / `config` / `logs` / `journal` / `video`, teleop and STOP ALL, liveliness token |
| `robot.py` | `RobotView` (inputs) and `RobotPort` (actions): the boundary to ROS. `FakeRobot` is used in tests. |
| `node.py` | rclpy node: implements `RobotPort` with base driver services, the Nav2 `navigate_to_pose` and `follow_path` (route lanes) actions, the peer topics `/fleet/peers` and `/fleet/locks/*`, `cmd_vel_teleop`, `speed_limit` and TF; publishes `status` for the Mega heartbeat |
| `nav_supervisor.py` | Runs `agv_navigation` as a child process and switches between slam, localization and odom_only |
| `maps.py` | SLAM `OccupancyGrid` → `LiveMapMsg` (each update while mapping) and `MapDoc` (on `stop_mapping`), `MapDoc` → map_server PNG + YAML |
| `convert.py` | LaserScan / SonarArray → `ScanMsg` / `SonarMsg`, AMCL covariance → localization score |
| `detection_rules.py` | Detection rules engine: camera detections + LiDAR ranges → slow / stop (hold) / alarm, only ever adding restrictions (docs/traffic_protocol.md §7) |
| `link.py` | Active network link (wired / Wi-Fi by route metric), IP and Wi-Fi signal; failover events and NETWORK-WEAK (failover itself: deploy/pi/network) |
| `system_health.py` | CPU, temperature, memory, disk and uptime from /proc and /sys |

## Safety rules applied here

- **Soft E-stop latches** (rule 4).
  - It disables motion, cancels navigation and drops manual control. It is accepted even while booting.
  - Only `release_estop` (engineer) unlatches it. Motion stays off until `enable_motion`.
- **Hardware stops become ESTOP / FAULT.** These come from the Mega (E-stop inputs, bumpers, sonar stop, heartbeat watchdog), or are a lost base driver, a silent LiDAR or a hub motor fault.
  - The agent cancels navigation.
  - It never re-enables motion: the Mega needs a new MOTION_ENABLE, which only `enable_motion` sends.
- **Manual control** (rule 5).
  - One session holds the control lock. Teleop is accepted only from that session, and only in MANUAL.
  - Speed is clamped to `manual_max_speed_m_s`, and teleop is replaced by zero after 300 ms without input.
  - Control is granted through one PC backend instance (`PcHeartbeat.instance_id`). Once that instance is silent for
    `control_pc_timeout_s` (AgentParams, 10 s), the agent drops the lock and goes to IDLE. The dead-man has already
    stopped the AGV; this only lets a restarted PC take control again. Without any PC heartbeat (tests), only the
    dead-man applies.
- **Boot with a latched Mega fault** (after a Pi reboot the Mega holds HEARTBEAT-LOST): boot completes in FAULT as
  soon as the base driver and Nav2 are up, so `clear_faults` is accepted at once. A mission that ran before the
  reboot is not resumed: an operator clears, enables motion and starts it again (P4.1 `pi-reboot`).
- **Audit** (rule 8): every command and state change is published as an event; the PC writes these to the audit log.

## Journal (P4.2)

The agent journals every event, every log record at or above `journal_min_level` (AgentParams, `info`) and a track
sample (pose, state, speed, battery, mission) every `journal_track_moving_s` (1 s) while moving, every
`journal_track_idle_s` (10 s) while standing and at every state change, to `<data_dir>/journal`
(`fleet_api.journal`; 4 MB segments, 200 MB in total). It does this with or without a PC. The bridge serves it on
`fcs/agv/<id>/journal` without taking the agent lock, so a large catch-up after a PC outage never delays the agent
loop. A failing disk only loses journal records (one error log), never stops the agent.

## Navigation modes

- `initial_nav_mode:=auto` (default): localization on the active stored map, starting from the last saved pose.
  With no map stored yet, it runs odom_only, and the AGV still boots to IDLE so it can be mapped or driven by hand.
- `start_mapping` switches to slam_toolbox. With `{auto: true}` the agent also explores: `frontier.py` finds reachable
  edges of unexplored floor, `explore.py` picks the next one, `core.py` stops it (docs/testbot.md section 9).
- `stop_mapping {map_id}`:
  1. converts the live SLAM map to a `MapDoc` and stores it as the next version;
  2. activates it, which restarts localization on it from the current pose.

  The PC then downloads the map with `config get`.
- Activating another map (`config activate map`) restarts localization on that map.

## Run

Usually started by `agv_bringup/agv.launch.py`:

```bash
ros2 launch agv_bringup agv.launch.py agv_id:=3                       # on the AGV
ros2 launch agv_bringup agv.launch.py sim:=true zenoh_listen:=tcp/0.0.0.0:7448 data_dir:=/tmp/agv1
```

| Parameter | Default | Meaning |
|---|---|---|
| `agv_id` | 1 | Fleet id (1..999) |
| `name` | AGV-<id> | Display name |
| `data_dir` | /data | Config store, map files, last pose, navigation log |
| `initial_nav_mode` | auto | `auto`, `slam` or `odom_only` |
| `boot_timeout_s` | 90 | Base driver and Nav2 must be up within this time, else FAULT |
| `max_speed_m_s` / `manual_max_speed_m_s` | 0.5 / 0.3 | Clamp for the speed limit and teleop. Lower only. |
| `sonar_max_range_m` | 4.0 | |
| `zenoh_mode` | peer | `peer` or `client` |
| `zenoh_listen` / `zenoh_connect` | [] | Zenoh endpoints, e.g. `tcp/0.0.0.0:7448` |
| `zenoh_multicast` | true | Multicast scouting (PC discovery on the LAN) |
| `manage_navigation` | true | Set false when navigation is started some other way |
| `wired_interfaces` / `wifi_interfaces` | [eth0] / [wlan0] | Interfaces for the link monitor (`TODO(hardware)`: Pi names) |

Not yet implemented:

- mission programs (`start_mission`), which arrive with agv_route in P3.2;
- video, which arrives with agv_vision in P2.2;
- `reboot`, which needs host integration (deploy/pi, P4.3);

## Tests

- **Windows, without ROS** (`.\scripts\test.ps1 -Only robot`): core semantics, the store, conversions, the supervisor,
  and the bridge over real Zenoh on loopback.
- **Container** (`.\scripts\robot.ps1 test`): colcon build and test of all robot packages.
- **End to end** (`.\scripts\robot.ps1 sim-agent`): the full stack plus the agent in simulation, driven through the fleet API.
