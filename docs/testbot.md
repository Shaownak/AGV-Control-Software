# Test bot: testing on a small skid-steer robot

A cheap way to try the whole system (Fleet Control Station, backend, Pi stack, Mega firmware, manual drive,
camera, soft E-stop) on real hardware before the AGV exists.

| Part | Test bot | Real AGV |
|---|---|---|
| Drive | 4 fixed wheels, skid steer (left pair + right pair) | 2 steered hub modules (swerve) |
| Motors | 12 V geared DC motors, **no encoders** | M0601 hub motors over RS485 |
| Motor drivers | 2 x IBT-2 (BTS7960), PWM from the Mega | hub motor controllers |
| Mega firmware | `pio run -e testbot` (115200 baud) | `pio run -e mega` (1 Mbaud) |
| Pi stack | `robot_type:=testbot` | `robot_type:=agv` (default) |
| Sensors | one USB webcam, optional RPLIDAR (section 8) | LiDAR, 8 sonars, bumpers, IMU, battery monitor, 2 cameras |
| What works | manual drive, dead-man, control lock, STOP ALL / soft E-stop, faults, camera video, audit log | everything |

Without a LiDAR there is no map, SLAM, localization or missions. The position on the map is dead reckoning
from the commanded wheel speeds (no encoders), so it drifts. That is expected.

The same safety rules apply as on the AGV: the Mega switches both bridges off when the Pi heartbeat is
missing for 200 ms, when no wheel command arrives for 200 ms, after a soft E-stop and after any fault. It
never starts again by itself (Clear faults + Enable motion from the UI). Manual drive keeps the 300 ms
dead-man, 0.3 m/s top speed and one controller at a time.

## 1. Wiring

```
                 12 V battery
                     |
              fuse + kill switch  (cuts motor power: your real E-stop)
                     |
        +------------+-------------+
        |                          |
   IBT-2 #1 (left)            IBT-2 #2 (right)          5 V buck converter (5 V 5 A)
   B+ / B-                    B+ / B-                    -> Raspberry Pi 5 (USB-C)
   M+ / M- -> both left       M+ / M- -> both right
              motors in                  motors in       Pi USB -> Arduino Mega (USB cable)
              parallel                   parallel        Pi USB -> webcam
```

IBT-2 logic header to the Mega:

| IBT-2 pin | Left IBT-2 -> Mega | Right IBT-2 -> Mega |
|---|---|---|
| 1 RPWM (forward) | D5 | D9 |
| 2 LPWM (reverse) | D6 | D10 |
| 3 R_EN + 4 L_EN (tie together) | D22 | D23 |
| 5 R_IS, 6 L_IS | not connected | not connected |
| 7 VCC | 5V | 5V |
| 8 GND | GND | GND |

- Put a **10 kOhm resistor from D22 to GND and from D23 to GND**. This keeps both bridges off while the
  Mega resets, is being flashed or is unplugged.
- The two motors on one side must turn the same way for "forward". If one fights the other, swap that
  motor's two wires.
- Size the fuse for the stall current of two motors on one side. The kill switch must cut the motor
  battery: software stops are not enough on their own.
- The pin map is in `firmware/agv_mega/include/pins_testbot.h`.

Optional E-stop button sensing: a normally-closed button between **D2** and GND. Set
`kEstopFitted = true` in `pins_testbot.h` and flash again. Pressing it (or a broken wire) then raises
ESTOP-A in the UI, and the bot stays stopped until you release and clear it.

## 2. Flash the Mega (Windows PC)

Plug the Mega into the PC over USB:

```powershell
cd firmware\agv_mega; ..\..\.venv\Scripts\pio.exe run -e testbot -t upload
```

Check: the on-board LED (L) blinks fast. That means "no Pi yet, motion off".

LED codes: fast blink = fault or no Pi; slow blink = Pi connected, motion not enabled; steady on = motion
enabled.

## 3. Build the install bundle (Windows PC, Docker Desktop running)

```powershell
.\scripts\robot.ps1 pi-image
.\scripts\pi-bundle.ps1
```

`pi-image` builds the robot software image (`robot/docker/out/agv-pi.tar`). The first build takes a long time,
because it cross-builds for arm64. `pi-bundle` puts everything the Pi needs into one folder,
`build/pi-bundle-testbot/`: the image, `install-testbot.sh`, `setup.sh`, the compose file, the udev rules, the
test bot config (`base_driver.yaml`) and `INSTALL.txt`.

## 4. Set up the Raspberry Pi 5

1. The Pi needs **64-bit** Pi OS (`uname -m` prints `aarch64`). Desktop or Lite both work, and an existing
   install is fine. It must be on the same network as the PC.
2. Plug the **Mega (USB) and the webcam into the Pi now**. Devices that are missing during setup are left
   out of the stack.
3. Copy the folder `build/pi-bundle-testbot` to the Pi (USB stick, or
   `scp -r build\pi-bundle-testbot <user>@<pi-ip>:~/`).
4. On the Pi:
   ```bash
   cd ~/pi-bundle-testbot
   sudo bash install-testbot.sh --dry-run     # optional: only shows the plan
   sudo bash install-testbot.sh               # options: --agv-id N, --pc-ntp <PC-IP>
   sudo reboot
   ```
   It installs Docker, loads the image, installs the test bot config to
   `/var/lib/fcs/config/base_driver.yaml` (kept if it already exists) and starts the stack. The stack starts
   by itself at every boot.
5. Check that the stack is running: `docker compose -f /opt/fcs/pi.compose.yaml logs -f`. You should see
   `hardware=testbot` from the base driver and `testbot firmware` from the Mega.

### Your robot's measurements

The defaults are placeholders. Edit the config, then restart the stack:

```bash
sudo nano /var/lib/fcs/config/base_driver.yaml
docker compose -f /opt/fcs/pi.compose.yaml restart
```

| Parameter | Set it to |
|---|---|
| `track_m` | distance between the left and right wheel centres (m) |
| `wheel_diameter_m` | wheel diameter (m) |
| `pwm_full_duty_rpm` | the motor's rated speed at 12 V (rpm) to start with; calibrate it in step 7 |
| `pwm_max_duty` | hard cap of the PWM (default 0.6 = 60 %). Raise it only after calibrating |
| `pwm_min_duty` | 0; raise to about 0.15 if the motors hum but do not turn at low speed |
| `motor_invert` | `[false, false]`; set `true` for a side that runs backwards |

The original is in the repository: `robot/agv_base_driver/config/base_driver_testbot.yaml`.

## 5. Start Fleet Control Station on the PC

Find the Pi's IP address (`hostname -I` on the Pi). In PowerShell, in the repository folder:

```powershell
$env:FCS_ZENOH_CONNECT="tcp/<PI-IP>:7447"; .\start.bat none desktop
```

This starts the backend and the desktop app with no simulator and tells the backend where the bot is. (The
development backend does not search the network by itself. `FCS_ZENOH_MULTICAST_SCOUTING=true` turns on the
search instead, but many Wi-Fi routers block it.) If a backend is already running, run `.\stop.bat` first.

Sign in (the first admin password is in `server/data/initial_admin_password.txt`). AGV-01 appears in the
fleet list.

## 6. First drive: wheels off the ground

Put the bot on a box so the wheels spin freely.

1. AGV-01 is IDLE, or FAULT with HEARTBEAT-LOST (the Mega latched it while the Pi was booting). For a fault:
   **Clear faults** (engineer or admin).
2. **Enable motion**. The Mega LED goes steady.
3. Open **Manual Drive**, take control, hold the dead-man and push forward a little.
4. Check:
   - forward: both sides turn forward. If a side turns backwards, set its `motor_invert` entry to `true`
     (the config above) and restart the stack.
   - turn left: the left side turns backwards, the right side forwards.
   - let go of the dead-man: the wheels stop within 0.3 s.
   - STOP ALL: the wheels stop and the bot shows ESTOP. Release it from the UI, then Enable motion again.
   - pull the Mega USB cable while driving: the wheels stop (Mega timeout), and the UI shows a FAULT.
5. Camera: open the camera view of AGV-01. You should see the webcam.

Sideways (crab) commands are ignored: a skid-steer bot cannot move sideways.

## 7. Calibrate the speed (on the floor)

Without encoders, the speed shown is the commanded speed. Make it match reality:

1. Drive straight forward at a low, steady speed `v_cmd` (for example 0.15 m/s) for a few seconds.
2. Measure the distance `d` (m) and the time `t` (s). Real speed `v_real = d / t`.
3. Set `pwm_full_duty_rpm` to `pwm_full_duty_rpm * v_real / v_cmd`. Restart the stack and check again.

Measure at a speed where the duty stays below `pwm_max_duty`:
duty = v_cmd * 60 / (pi * wheel_diameter_m) / pwm_full_duty_rpm. If the bot is still slower than commanded at
0.3 m/s after calibration, raise `pwm_max_duty` step by step (at most 1.0).

Skid-steer wheels slip when turning, so the turn rate on the map is less accurate than straight driving.
The Tuning screen's odometry wizard (angular scale) can improve it.

## 8. Optional: RPLIDAR A2

With a LiDAR the bot can build a map (Map Studio) and locate itself on it **while you drive it by hand**. Goals and
missions are refused: the navigation setup is for the swerve AGV. The LiDAR does not stop the bot in manual drive.

**Power first.** The LiDAR motor draws a lot of current when it starts. With a supply that does not announce 5 A
(any plain buck converter), the Pi 5 limits all USB ports together to 600 mA. The LiDAR start then trips the limit,
and the Mega and the webcam lose power too. Use one of these:

- a separate 5.0 V supply (2 A or more, never above 5.2 V) on the 5 V port of the LiDAR's USB adapter, with the
  adapter's USB port on the Pi (safest), or a powered USB hub, or
- if the supply really delivers 5 V 5 A: add `usb_max_current_enable=1` to `/boot/firmware/config.txt` and reboot.

`sudo dmesg | grep over-current` must stay empty after the LiDAR has started.

**Speed switch.** The USB adapter has a switch for 115200 / 256000. Set it to **256000** for the A2M12 (115200 for the
A2M8), then unplug and replug the adapter: it reads the switch at power-up. On the wrong setting the LiDAR can spin
but never sends data.

**Bench test** (on the Pi, motor battery off):

```bash
docker run --rm -it --name lidar-test --network host -e ROS_DOMAIN_ID=77 \
  --device "$(readlink -f /dev/agv_lidar)":/dev/agv_lidar fcs/agv-pi:jazzy \
  ros2 run rplidar_ros rplidar_composition --ros-args -p serial_port:=/dev/agv_lidar \
  -p serial_baudrate:=256000 -p frame_id:=laser -p angle_compensate:=true -p scan_mode:=Sensitivity
```

It must print the firmware version and health OK. `RESULT_OPERATION_TIMEOUT` means no answer: check the speed
switch first, then the power, the cable between the LiDAR and its USB adapter, and the baud rate (A2M12: 256000,
A2M8: 115200). `malloc(): invalid size` means an image older than TB.5 (driver 2.1.0): install a newer one.

**Turn it on:** run the installer again with the LiDAR connected (`--lidar true`, and `--lidar-baud 115200` for an
A2M8), or set `LIDAR=true` in `/opt/fcs/.env`, then `docker compose -f /opt/fcs/pi.compose.yaml up -d`. From then on a silent LiDAR is
a fault (LIDAR-FAIL) that stops the bot. `--lidar false` turns it off again.

**USB drop:** when the LiDAR disappears from USB and comes back, the driver restarts by itself within about 10 s. The
bot is in fault meanwhile and does not move on by itself.

**Mounting:** level, with a free view all round; the default yaw fits a LiDAR with its cable to the back. Enter the
position of the LiDAR centre relative to the midpoint between the wheels (x forward, y left) on the Tuning screen, or
as `lidar_x_m:=0.11` lines in `/var/lib/fcs/config/launch_args`, then restart the stack. Check the yaw: an
object held in front of the bot must appear in front of it on the map.

**Make a map and routes:**

1. Map Studio -> Mapping (SLAM) -> choose the bot -> Start mapping. The map appears at once.
2. Drive slowly through the whole area in Manual Drive. The walls and the floor grow in 2D and 3D; the blue line is
   the driven path. Dark areas have not been seen yet.
3. Back in Map Studio, enter a map id and press "Stop and save map".
4. Route editor -> "Suggest routes": enter the bot's widest width. Lanes are laid through the middle of the free floor,
   never through unexplored space. Check them, move or delete what does not fit, then save.

The LiDAR sees one height only: table tops, cables and stairs are not on the map. Without self-driving (section 9) the
test bot cannot follow the routes by itself.

## 9. Self-driving and auto mapping (off by default, attended only)

With self-driving on, the bot can drive to a point on the map, follow saved routes, and map a floor by itself. It
drives at 0.15 m/s at most and turns on the spot. It has no encoders, so its movement is measured by comparing LiDAR
scans (`agv_navigation/scan_odometry.py`).

**It does not see** stairs, steps or drops, cables, table tops, or anything lower or higher than the LiDAR. Use it only
on one flat floor with stairs blocked, with people and pets out, and stay within reach of the motor power switch. A
front bumper wired to the Mega is strongly recommended.

**Before switching it on:**

1. Wheels off the ground: forward, backward, left and right turn the right way in Manual Drive; STOP ALL stops them.
2. On the floor, by hand: set `pwm_full_duty_rpm` so that the bot really moves at the speed shown, and raise
   `pwm_min_duty` if the motors hum without turning at 0.06 m/s or during a slow turn.
3. Map one room by hand. The walls must come out straight and single. Doubled walls mean that the movement is not
   measured well: do not go on.
4. Diagnostics -> `scan_odometry` must say "movement measured by the LiDAR" while driving.
5. Measure the outer length and width of the bot, wheels and cables included.

**Switch it on** for this bot in `/var/lib/fcs/config/launch_args`, then restart the stack:

```
autonomy:=true
body_length_m:=0.40   # measured!
body_width_m:=0.32    # measured!
```

Without the two sizes self-driving stays off (message in the container log). Remove the lines to switch it off.

**Auto map:** Fleet -> click the bot -> Enable motion, then Map Studio -> "Auto map (drives by itself)". The bot drives to the nearest large piece
of unexplored floor until nothing reachable is left, then waits for you to name and save the map. It also continues
a map you began by hand. It skips openings narrower than its diagonal plus 8 cm.

**It stops, and never goes on by itself,** after STOP ALL, an E-stop or any fault, "Stop driving", motion disabled, a
silent LiDAR, scans that do not match for 2 s, the app closed or disconnected for 5 s, 5 unreachable places in a row,
or 30 minutes. The map so far is kept in all these cases. Driving to a point or along a route does not need the app;
it stops for the other reasons. Obstacles at LiDAR height slow it down and stop it.
Within 5 cm of something it no longer moves at all, not even to turn away: move it back by hand or in Manual Drive.

Simulation check of all this: `.\scripts\robot.ps1 sim-testbot-auto`.

## Limits of the test bot

- No sonars or bumpers, and the optional LiDAR does not stop manual driving (it does stop self-driving). Nothing stops the bot before it hits something except you, the dead-man and
  STOP ALL. Drive slowly, and keep a hand on the kill switch.
- No battery monitor: the battery shows 0 % (unknown). Watch the 12 V battery yourself.
- Open loop: the speed changes with battery voltage and load.

## Try it without hardware

`ros2 launch agv_bringup agv.launch.py sim:=true robot_type:=testbot` in the dev container runs the same
profile (skid kinematics, no LiDAR fault, one camera) on the mock Mega. Add `lidar:=true nav_mode:=slam` to try
mapping with a simulated LiDAR.
