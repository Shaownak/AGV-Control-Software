# Hardware bring-up checklist — one AGV

Work through this once per AGV, top to bottom, before it joins the fleet. Each section ends with a sign-off. Keep
the filled copy with the AGV's records (AGV id, serial numbers, versions, measurements, who signed). Stop at the
first failed safety check and fix it before going on.

Two people for every powered test: one runs the test, one stands at the hardware E-stop. Wheels off the ground
(AGV on blocks) until §4 says otherwise.

| AGV id | Chassis serial | Pi serial | Mega firmware | AGV image | Date | Engineers |
|---|---|---|---|---|---|---|
| | | | | | | |

## 0. Facts you need first (open items in progress.md → Blockers)

These are not known to the software yet; several checks below cannot pass without them. Record the values here.

| Item | Needed for | Value |
|---|---|---|
| Arduino wiring / pin map (firmware `include/pins.h` is a proposal) | firmware build | |
| How the E-stop state is sensed (aux contact or opto, polarity) | E-stop inputs | |
| Bumper switch type (NO / NC) | bumper inputs | |
| Contactor driver MOSFET gate pull-down present (must be: contactor open when the Mega is unpowered or resetting) | safety rule 1 | yes / no |
| TB6600 microstep DIP setting → steps per degree | steering | |
| Steering limits from the hub-motor cable (min / max, centi-degrees) | steering range | |
| Homing sensor offsets, inductive sensor level interface (6–36 V) | homing | |
| Sonar mounting angles (8) and positions | sonar stop + costmap | |
| Track (distance between the two hub modules), motor directions | kinematics | |
| M0601 hub motor RS485 protocol | hub motor driver (`M0601Bus` is a stub) | |
| INA226 shunt value, WS2812B LED count | battery, lights | |
| LiDAR, IMU, camera mounting (x, y, z, yaw) | URDF launch arguments | |
| USB vendor/product ids of the Mega, LiDAR, RS485 adapter, cameras | udev names | |
| Dock marker plate and charging contacts geometry, charging current threshold (0.5 A assumed) | docking | |
| Detection model + licence, Hailo HEF, CPU ONNX fallback; HailoRT .debs | vision | |

The firmware refuses to enable the motors (CONFIG_INVALID) until the Pi has sent every hardware-dependent value, so
placeholders can never move the AGV.

## 1. Mechanical and electrical inspection (power off)

- [ ] Frame, hub motors, steering modules and casters tight; wheels turn freely; steering turns freely within the
      cable range.
- [ ] Battery fused; main switch, contactor and E-stop chain wired as drawn. Every E-stop button opens the chain
      (measure with a meter).
- [ ] Bumpers switch cleanly at both ends of travel.
- [ ] Mega, Pi 5 (with active cooler and AI HAT+), LiDAR, sonars, IMU, cameras, RS485 adapter mounted and strain
      relieved; USB cables secured (an unplugged Mega USB stops the AGV, by design).
- [ ] Lights: LED strip and signal tower connected.

Signed: ____________

## 2. Arduino bench test (motor power off, contactor wired to a test lamp or meter)

Flash: `cd firmware/agv_mega` then `..\..\.venv\Scripts\pio.exe run -e mega -t upload`
(`-e mega_115200` if 1 Mbaud is unreliable). Use a USB-serial test script or the Pi's base driver in mock-motor mode.

- [ ] HELLO / HELLO_ACK; all CONFIG keys accepted; CONFIG_INVALID clears only when every required key is set.
- [ ] Heartbeat at 20 Hz, then stop it: contactor opens **within 200 ms**, lights show fault. *(rule 2)*
- [ ] Each E-stop input and each bumper opens the contactor and **latches** until FAULT_CLEAR + MOTION_ENABLE.
- [ ] Each of the 8 sonars reads a plausible range; an obstacle closer than 250 mm in the direction of travel while
      "moving" gives SONAR_STOP and opens the contactor; standing still it does not.
- [ ] Homing of both steering modules from several start angles ends straight ahead and never goes beyond the cable
      range; a missing home sensor gives HOMING_FAILED.
- [ ] IMU (gyro, accel, temperature) and battery (voltage, current sign) plausible.
- [ ] LED patterns and tower follow the state (idle, running, fault, E-stop, charging).
- [ ] CRC errors stay near 0 at 1 Mbaud with the LED strip animating.
- [ ] Hang the loop / pull USB during motion enable: the MCU watchdog resets with the contactor **open**.

Signed: ____________

## 3. Pi and AGV software

- [ ] 64-bit Raspberry Pi OS (bookworm) or Ubuntu 24.04 installed; hostname set to `agv-<id>` (by hand).
- [ ] udev: `ls -l /dev/agv_mega /dev/agv_lidar /dev/agv_rs485` all present (fix the ids in
      `deploy/pi/99-fcs-agv.rules` first if not).
- [ ] `sudo ./setup.sh --agv-id <id> --image-tar agv-pi.tar --pc-ntp <pc-ip> --nm-profile ... --hailort-deb ...`
      completed; rebooted ([engineer_guide.md](engineer_guide.md) §3).
- [ ] `chronyc tracking`: offset to the PC below 50 ms.
- [ ] Hardware watchdog active: `systemctl show -p RuntimeWatchdogUSec` shows 15 s.
- [ ] Per-robot base driver values (track, motor directions, Mega config keys) in
      `/var/lib/fcs/config/base_driver.yaml`; mock hardware off (needs the M0601 driver).
- [ ] The AGV appears in the app: Booting → Homing → Idle. Diagnostics → Health all OK; **Self-test** passes.

Signed: ____________

## 4. Safety chain sign-off (on the floor, clear area, 0.2 m/s)

The AGV must pass every line. Repeat after any change to wiring, firmware or the safety parameters.

- [ ] **Hardware E-stop**, each button, while driving: motors stop, state E-stop, no restart until the button is
      released **and** an engineer clears faults **and** motion is enabled. *(rules 1, 2, 4)*
- [ ] **Bumper**, front and rear, while driving: stop and latch as above.
- [ ] **Sonar stop**: a box moved into the direction of travel closer than 250 mm stops the AGV.
- [ ] **Pi heartbeat**: `docker compose -f /opt/fcs/pi.compose.yaml stop` while driving: contactor opens within
      200 ms. Start again: the AGV boots into Fault (HEARTBEAT-LOST) and does not move until cleared and enabled.
- [ ] **Command timeouts**: manual drive, release the joystick: wheels stop within 300 ms. Autonomous goal, stop the
      navigation output: wheels stop within 500 ms. *(rule 3)*
- [ ] **Soft E-stop** (side panel, Esc, STOP ALL) latches; only an engineer can release it (an operator account
      cannot); after release the AGV is Idle with motion disabled and does not resume. *(rule 4)*
- [ ] **Manual control**: a second user cannot take control while one holds it; top speed never above 0.3 m/s
      (measure). *(rule 5)*
- [ ] **Limits**: autonomous top speed never above 0.5 m/s and acceleration within 0.44 m/s² (measure with the
      odometry log or a tape and stopwatch). *(rule 6)*
- [ ] **Collision monitor**: a person stepping into the stop zone (LiDAR) stops the AGV; a glass panel or low
      obstacle the LiDAR misses is seen by the sonars.
- [ ] **Audit**: every command of this section is in the audit log with user and time. *(rule 8)*

Signed (two engineers): ____________ ____________

## 5. Motion, sensors and localization

- [ ] Drive 1 m straight, 1 m crab, one full spin at 0.2 m/s; odometry within 2 % of a tape measurement.
- [ ] Steering follows commands across the whole range; wheel flip at the range ends works.
- [ ] Hub motor faults are reported (MOTOR-FAULT) and stop the AGV.
- [ ] Navigation controller loop rate on the Pi 5 at 20 Hz (navigation log, `/var/lib/fcs/logs/navigation.log`); if not, lower the MPPI batch size.
- [ ] Map the area (Map Studio SLAM), then localize from a station pose: position error below 5 cm, localization
      quality stays high while driving.

Signed: ____________

## 6. Calibration (Tuning screen, wizards, in this order)

- [ ] IMU bias (standing still 10 s); check it again warm after 30 min.
- [ ] Odometry linear (2 m, tape measurement) and angular (one turn).
- [ ] LiDAR mounting against a squared flat wall at a measured distance.
- [ ] Steering zero (measured wheel angles). **TODO(hardware):** confirm the sign of the home offset.
- [ ] Camera intrinsics, front and rear (printed 9x6 checkerboard, 25 mm squares, 8+ views).
- [ ] Motor step response once the hub-motor gains exist.
- [ ] Each proposal saved as a parameter version; version number recorded: ______

Signed: ____________

## 7. Cameras and detection

- [ ] Both cameras stream at 1280x720, 15 fps through the USB hub (Fleet → side panel → camera).
- [ ] Detector backend `hailo` (not `cpu` / `mock`) in Diagnostics; inference rate and latency recorded: ______
- [ ] A person at 2 / 5 / 10 m: bearing and LiDAR range agree within the detection rules' needs; the slow and stop
      rules act at the configured distances and release after the hold time.

Signed: ____________

## 8. Docking and charging

- [ ] Dock marker detected from the staging pose; docking repeatable (10 dockings, position spread recorded: ______).
- [ ] Contacts close at the docked pose; charging current seen with the right sign; CHARGING state.
- [ ] Undocking leaves the dock clear; the dock reservation is freed (another AGV can dock).
- [ ] Auto-charge: an idle AGV below 25 % goes to a free charger after a quiet minute.

Signed: ____________

## 9. Network

- [ ] Wi-Fi signal along every route above −75 dBm (no NETWORK-WEAK alarm on a full loop).
- [ ] Wired + Wi-Fi: pull the cable on a moving AGV: failover event, the AGV does not stop.
- [ ] AGVs see each other (peer traffic): two AGVs at one crossing take turns (zone lock).
- [ ] The PC reaches the AGV with multicast, or with `zenoh_connect = ["tcp/<agv-ip>:7447"]`.

Signed: ____________

## 10. Release to the fleet

- [ ] Added to the site roster (Settings); map, route graph, missions and detection rules published to it.
- [ ] AGV backup taken (`deploy/pi/backup.sh`), PC backup taken.
- [ ] Pilot test plan run with this AGV in the fleet ([pilot_test_plan.md](pilot_test_plan.md)).

Released by: ____________ Date: ________
