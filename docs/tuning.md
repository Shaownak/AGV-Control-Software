# Tuning and calibration (P3.6)

Tunable AGV parameters, their versions on the PC, how they reach the AGV, and the calibration wizards that
measure them. Code: `fleet_api/params.py` (catalog + `ParamSet`), `server/src/fcs_server/api/tuning.py`,
`robot/agv_agent/agv_agent/calibration.py`, `robot/agv_bringup/agv_bringup/tuning.py`, UI `screens/Tuning.tsx`.

## 1. Catalog

Every tunable parameter has a name, group, unit, default, range and a target (`fleet_api.params.PARAM_SPECS`,
served by `GET /api/v1/params/catalog`):

| Group | Parameters | Target | Applies |
|---|---|---|---|
| steering | `home_offset_left_deg`, `home_offset_right_deg`, `min_deg`, `max_deg` | Mega config keys (`home_offset_cdeg_*`, `steer_min/max_cdeg`, x100) | after restart (sent at link start, homing) |
| drive | `wheel_diameter_m` | base driver | after restart |
| drive | `track_m` | URDF + base driver | after restart |
| drive | `speed_kp`, `speed_ki` | base driver -> hub motors | live; **TODO(hardware)**: the M0601 protocol is unknown, the mock models kp only |
| odometry | `linear_scale`, `angular_scale` | base driver | live |
| imu | `gyro_bias_z_rad_s` | base driver (subtracted from the yaw rate) | live |
| lidar | `x_m`, `y_m`, `yaw_rad` | URDF (laser mounting) | after restart |
| camera_front / camera_rear | `fx`, `fy`, `cx`, `cy`, `k1`, `k2` | agent (detection bearings from fx) + stored for the vision node | live |

Speed and acceleration limits are **not** in the catalog (safety rule 6: they come from the site configuration).

## 2. Versions, publish and rollback

- The PC keeps every version per AGV (`doc_versions`, kind `params`, doc id `agv_<id>`): `params_version`,
  `values` (only explicitly set parameters; the rest use the catalog default), `note`, `based_on`, author, time.
- `PUT /agvs/{id}/params {values, note, base_version}` (engineer): validated, saved as latest + 1 (409 when
  `base_version` is stale), published to the AGV as config kind `params`, doc `tuning`. The reply lists which
  changed parameters applied now (`live`) and which apply after the AGV restarts (`restart`).
- `POST /agvs/{id}/params/rollback {version}` (engineer): publishes that version's values again **as a new
  version** with `based_on` set. History only grows; the AGV's version always increases (it refuses older ones).
- `GET /agvs/{id}/params[?version]` (latest or one version, plus the version stored on the AGV),
  `GET /agvs/{id}/params/versions` (history with the parameters each version changed).
- Every save, rollback and publish is audited.

## 3. On the AGV

- The agent validates the set (`fleet_api.params.ParamSet`), stores it (`<data>/config/params/tuning.msgpack`),
  sets the live base driver parameters through `base_driver/set_parameters` (the base driver checks the ranges
  again and refuses non-live names), and updates the cameras' field of view for the detection rules. An event
  `parameters vN: X applied now, Y after restart (...)` reaches the audit log.
- At start, `agv.launch.py` reads the stored set (`agv_bringup.tuning`) and passes the explicitly set values as
  URDF arguments and base driver parameters (Mega keys as `mega.<key>`). Values that are not set keep the launch
  defaults. The AGV needs neither the PC nor the network for this.

## 4. Calibration wizards

Wizards run on the AGV inside **manual control**: the engineer's UI takes the control lock (rule 5), then drives
the wizard with `POST /agvs/{id}/calibration {action, session_id, procedure, inputs}` (fleet API command
`calibrate`, engineer, checked again on the AGV). Actions: `start`, `next`, `input`, `cancel`, `status`.
Status polls (every 250 ms from the UI) are not audited and double as the keepalive.

Phases: `ready` (place the AGV; start inputs) -> `running` (samples, some procedures move) -> `input`
(measurements) -> `done` (result + proposal) | `failed` | `cancelled`. The AGV never changes its own
parameters: the proposal is copied into the UI's parameter draft and saved as a new version.

Wizard motion uses the teleop path, so the manual limit, the base driver's 300 ms command timeout, the Mega's
safety chain and the detection rules apply (a stop rule holds the wizard and says so). On top: <= 0.2 m/s and
0.3 rad/s with 0.2 m/s² ramps (`CalibParams`), and the motion stops when the polls stop for 1 s, on leaving manual
control (E-stop, fault, release) or on cancel.

| Procedure | What happens | Reference | Proposal |
|---|---|---|---|
| `imu_bias` | stands still 10 s (fails if it moves) | mean gyro z | `imu.gyro_bias_z_rad_s` (+ residual) |
| `odometry_linear` | drives `distance_m` (2 m) straight, stops, settles | tape measurement, else the LiDAR distance to a wall ahead | `odometry.linear_scale` x reference / odometry |
| `odometry_angular` | spins `turns` (1) on the spot | integrated gyro (calibrate the bias first) | `odometry.angular_scale` x gyro / odometry |
| `lidar_offset` | reads the LiDAR 2 s while squared to a flat wall at a measured distance | total-least-squares wall fit | `lidar.yaw_rad` - wall angle, `lidar.x_m` + (measured - fitted) |
| `steering_zero` | creeps 5 cm so both wheels point straight | measured wheel angles; optional mechanical stops | home offsets - measured angle; range = stops ∓ 5° (**TODO(hardware)**: confirm the offset sign) |
| `motor_step` | speed step (`step_m_s`, `duration_s`) | measured wheel-odometry speed | none: rise time, overshoot, steady error to compare gains |
| `camera_intrinsics` | captures checkerboard views (9x6 inner corners, 25 mm) via `camera_<name>/calib_capture`, then `calib_solve` (OpenCV) | 8+ distinct views | `camera.<name>.fx/fy/cx/cy/k1/k2` |

## 5. Simulation

`robot.ps1 sim-serve -StartPose "11,3,0" -SimArgs "sim_encoder_scale:=1.05 sim_gyro_bias_rad_s:=0.01
sim_lidar_yaw_error_rad:=0.035"` injects errors the wizards must find: the mock hub motors report speeds x1.05,
the simulated gyro has a bias, the simulated LiDAR is mounted 2° off the URDF. The mock base driver publishes
`sim/truth_odom` (true wheel speeds) for the simulated LiDAR and gyro. The mock camera renders synthetic
checkerboard views with fx = 1000 px (`mock_fx_px`). `scripts/tuning_backend_e2e.py` runs all wizards through the
backend, saves, rolls back, and (`--after-restart`) checks the restart-time parameters.
