# agv_base_driver

Drives the two-module swerve base. It talks to the Arduino Mega over USB serial
([docs/serial_protocol.md](../../docs/serial_protocol.md)) and to the two M0601 hub motors over RS485
([docs/hub_motor_bus.md](../../docs/hub_motor_bus.md)). It turns `cmd_vel` into steering angles and wheel speeds
and publishes odometry, IMU, battery, sonar and steering state.

Safety stays on the Mega (contactor, 200 ms heartbeat watchdog, E-stop, bumpers, sonar stop). This driver adds:

- **Command timeouts** (safety rule 3): zero wheel speed if `cmd_vel_teleop` is older than 300 ms or `cmd_vel`
  is older than 500 ms. Fresh teleop wins over `cmd_vel`.
- **Limits** (rule 6): speed (0.5 m/s, manual 0.3 m/s), yaw rate, 0.44 m/s² acceleration and yaw acceleration.
  No single wheel exceeds the speed limit while turning.
- **Steering coordination**: both wheels are slowed by cos(worst steering error) and stop beyond 90°. The
  wheel flip keeps each module inside its steering range.
- **No auto-resume**: if the Mega opens the contactor, the enable request is dropped. Motion needs
  `clear_faults` plus a new `motion_enable true`.

## Layout

| Module | Purpose |
|---|---|
| `protocol.py` | COBS + CRC16 framing and message classes (mirror of `firmware/agv_mega/lib/fcs_protocol`; golden frames are checked on both sides) |
| `mega_config.py` | Mega config keys, ranges, defaults and `config_crc` (a test compares them with the firmware table) |
| `arduino_link.py` | Start-up sequence HELLO → CONFIG → READY, 20 Hz heartbeat, steering targets, link loss and Mega reset recovery |
| `mock_arduino.py` | Simulated Mega (handshake, homing, contactor rules, sensors) |
| `hub_motor_bus.py` | `HubMotorBus` interface, `MockHubMotorBus`, `M0601Bus` stub (`TODO(hardware)`) |
| `swerve.py` | Inverse and forward kinematics, wheel flip, alignment scale |
| `core.py` | Command selection, timeouts, limits, ramps |
| `odometry.py` | Pose integration from measured module states |
| `driver.py` | `BaseDriver.step()`: one ROS-free control cycle |
| `node.py` | rclpy node (topics, services, parameters, diagnostics) |

## Run

```bash
# in the dev container (scripts/robot.ps1 shell) or on the Pi
ros2 launch agv_base_driver base_driver.launch.py agv_id:=1 use_mock_hardware:=true
```

Topics are under `/agv_<id>/`:

- Subscribed: `cmd_vel`, `cmd_vel_teleop`, `status`.
- Published: `odom`, `imu`, `steering_state`, `base_status` (10 Hz, `agv_interfaces/BaseStatus`), `battery`, `sonar` (no echo = +inf), `sonar/range_<n>` (no echo =
  `max_range`, because Nav2's collision monitor rejects +inf), and `/diagnostics` (1 Hz).
- Services: `home_steering` (`agv_interfaces/HomeSteering`), `motion_enable` (`std_srvs/SetBool`),
  `clear_faults` (`std_srvs/Trigger`).

## Parameters

See [config/base_driver.yaml](config/base_driver.yaml). Units are in the names, and each one is validated at start-up.

- Speed and timeout limits default to `fleet_api.limits`; they may be lowered per site.
- `mega.*` holds the Mega config, sent at every link start-up. Its steering range also limits the kinematics.

`TODO(hardware)`:

- track width;
- motor inversion;
- all required `mega.*` keys (steps/deg, steering limits, home offsets, sonar angles);
- the M0601 protocol. Until it is implemented, `use_mock_hardware` defaults to `true`.

With `hardware:=mock`, `sim_battery.py` simulates the pack: it drains with time and speed and charges at `sim_battery_charge_pct_min` while `sim/dock_contact` (sim_scan) is true. Parameters: `sim_battery_start_pct` (80), `sim_battery_charge_pct_min` (30) and `sim_battery_drive_drain_pct_min` (0.5).

## Tests

Windows, without ROS (from the repo root):

```powershell
cd robot/agv_base_driver; $env:PYTHONPATH="."; ..\..\.venv\Scripts\python.exe -m pytest -q test
cd ..; ..\.venv\Scripts\python.exe -m ruff check .; ..\.venv\Scripts\python.exe -m mypy
```

In the dev container: `.\scripts\robot.ps1 test`, which runs colcon build and test for all robot packages.

## Calibration parameters (P3.6, docs/tuning.md)

| Parameter | Default | Live | Meaning |
|---|---|---|---|
| `odom_linear_scale` | 1.0 (0.8–1.2) | yes | wheel odometry distance correction |
| `odom_angular_scale` | 1.0 (0.8–1.2) | yes | wheel odometry rotation correction |
| `gyro_bias_z_rad_s` | 0.0 (±0.1) | yes | subtracted from the published yaw rate |
| `motor_speed_kp` / `motor_speed_ki` | 1.0 / 0.0 | yes | hub motor speed loop gains — TODO(hardware): not sent to the M0601 yet; the mock's response time is `tau / kp` |
| `sim_encoder_scale`, `sim_gyro_bias_rad_s` | 1.0, 0.0 | no | hardware:=mock only: simulated sensor errors for the wizards |

The agent sets the live ones through `base_driver/set_parameters`; other names are refused at runtime (they apply
at the next start, from the launch file). With hardware:=mock the node also publishes `sim/truth_odom` (true wheel
speeds), which the simulated LiDAR and gyro follow.
