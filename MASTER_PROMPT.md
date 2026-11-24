# Master Prompt: AGV Fleet Control Software (working name: Fleet Control Station, FCS)

You are building a complete, production-quality fleet control system for industrial AGVs. It has three parts: on-robot software (Raspberry Pi 5 + Arduino Mega), a PC backend, and a Tauri desktop app. Work through the phases below in order, keep the repository always buildable, and record progress in `progress.md` so any later session can resume exactly where the last one stopped.

---

## 0. Session protocol (read this first, every session)

1. **At the start of every session**, read `CLAUDE.md` and `progress.md` before doing anything else. If they do not exist, this is the first session: create them (Section 11 gives the template) as your first action, then start Phase 0.
2. **Resume from `progress.md`.** Continue the task listed under "In progress". Do not restart finished work and do not re-plan the project.
3. **Work in small tasks** (roughly 30–90 minutes of work each). After each task:
   - run the relevant tests and linters;
   - update `progress.md` (move the task to Done, set the next task, note decisions and blockers);
   - make a git commit: `<phase>.<task>: <summary>` (for example `P1.4: swerve inverse kinematics + tests`).
4. **Before any long-running operation** (large refactor, big dependency install, Docker build), first write what you are about to do in `progress.md` under "In progress", with the exact next step, so an interrupted session can continue.
5. **Never mark a task done unless its tests pass.** If something can only be verified on real hardware, mark it `DONE (sim) – needs hardware test` and list it under "Hardware tests pending".
6. **Don't invent hardware facts.** If a protocol, register map or pinout is unknown, build behind an interface with a mock implementation, add a `TODO(hardware)` comment, and log it under "Blockers / needs human" in `progress.md`. Then keep going with other tasks; don't stop the whole project.
7. Keep `CLAUDE.md` short (under 150 lines): project summary, repository map, how to build, run and test each part, coding rules, and the hard safety rules from Section 7. Update it when the structure changes.

---

## 1. What the system does

A PC-based control station for a fleet of up to 10 AGVs (designed so more can be added) on one factory floor.

**The AGVs are fully autonomous.** They run predefined routes and mission programs stored on the robot, coordinate traffic directly with each other (peer to peer), follow and overtake each other, and **must keep working when the PC is off**. The PC is used to create maps, routes and missions, to monitor, view cameras, drive manually, tune, calibrate and troubleshoot.

Functional modules:

1. Connectivity and fleet registry: AGVs connect over wired Ethernet or Wi-Fi with the same protocol, are auto-discovered, and show link type, signal and latency.
2. Mapping and path planning: build SLAM maps, edit them (zones, no-go areas, stations, lanes), define a route graph, and publish it to the AGVs.
3. Camera and vision: live feed from any selected AGV; **object detection runs on the AGV** (Raspberry Pi AI HAT+, Hailo-8, 26 TOPS) so the AGV can make decisions from it; detection boxes are overlaid in the UI.
4. Speed control: per-AGV, per-lane and per-zone speed limits; live speed; acceleration limits.
5. Real-time navigation display: top-down live map with every AGV's pose, heading, path, LiDAR scan and status.
6. Power and state control: motion enable/disable, pause, resume, soft E-stop (latched), reboot the Pi, STOP ALL.
7. Tuning and calibration: guided wizards for steering zero and range, hub motor gains, odometry, IMU and LiDAR offsets, camera intrinsics, with versioned parameters and rollback.
8. Manual control: on-screen joystick and gamepad, with x, y and rotation (crab and spin presets), a dead-man timeout and an exclusive control lock.
9. Diagnostics and troubleshooting: health page per AGV, fault codes with suggested fixes, self-test, log viewer and export.

Additional features: mission programs; following and overtaking; peer zone locks; battery management and auto-docking; alarms and notifications; user roles (operator, engineer, admin) and audit log; log upload and replay; analytics (Phase 4+); status lights (LED strip and signal tower) that mirror the AGV state.

---

## 2. Hardware (from the team's AGV Budget Plan; do not substitute parts)

- **Chassis:** 600 × 450 mm, two-level steel frame, 20–30 kg payload. **Two steered hub wheels** at the side midpoints plus four casters. This is a **two-module swerve drive**: it can go straight, crab sideways or diagonally, and spin in place.
- **Drive:** 2 × M0601 direct-drive hub motors (102 mm wheel, 18 V, 115 rpm, built-in FOC driver and encoder, **RS485 control**) on one RS485 bus through a **USB-RS485 adapter on the Pi**. The M0601 RS485 command protocol is **not yet known**. Implement a `HubMotorBus` interface plus a mock, and log a blocker asking for the protocol document.
- **Steering:** 2 × NEMA 23 steppers (23HS5628, 2.8 A) with TB6600 drivers (step/direction from the Arduino), through a 4:1 HTD 5M timing belt to the steering shaft. Each has an inductive homing sensor (LJ12A3-4-Z/BX, NPN, NO) to find straight ahead at power-up. Steering range is limited by the hub motor cable; it is a configurable firmware limit (to be measured).
- **Main computer:** Raspberry Pi 5 8 GB, with the Raspberry Pi AI HAT+ 26 TOPS (PCIe) and the Active Cooler.
- **Microcontroller:** Arduino Mega 2560 over USB serial to the Pi. It handles the steppers, homing, 8 × HC-SR04 sonars (trigger one at a time, about 4 Hz full sweep), 4 × bumper limit switches (one per corner), an MPU9250 IMU (I2C; use gyro and accelerometer, magnetometer off), 2 × E-stop state inputs, an INA226 battery voltage/current sensor (I2C), a WS2812B LED strip (one pin), a signal tower (through a MOSFET or relay), and **the MOSFET that drives the motor contactor coil**.
- **Sensors on the Pi:** RPLIDAR A2M12 (USB), 2 × Rapoo C260 1080p USB webcams. A powered USB 3 hub is required (5 USB devices).
- **Power:** 2 × 4S LiPo (14.8 V nominal). Two E-stop buttons in series with the motor contactor coil (a hardware stop that doesn't depend on software). A 5 V 5 A supply for the Pi; 5 V 3 A bucks for the rest.
- **Dock:** floor docking station with spring contacts and a LiDAR/camera marker.
- **Performance limits (from the load check):** top speed about 0.5 m/s, acceleration about 0.44 m/s², ramps under about 2.5°.

---

## 3. Architecture and key decisions (final; do not revisit)

- **AGV software:** Raspberry Pi OS 64-bit (Bookworm) as the host, with **ROS 2 Jazzy in Docker** (arm64) and the Hailo device (`/dev/hailo0`), serial devices and cameras passed through. HailoRT and hailo-apps on the host or in the container, whichever works; document the choice.
- **PC software: Windows-native, no ROS on the PC.** The backend and the Tauri app run natively on Windows 10/11 (and must also build on Linux). **Everything on the PC side runs on this one PC**; there is no separate server. **Never ask the user to install ROS on Windows.**
- **Fleet API (the boundary between PC and AGVs):** the AGV agent bridges ROS internally to a ROS-free **fleet API over Zenoh** (key expressions `fcs/agv/<id>/...`, MessagePack payloads, versioned schema). It carries status, pose, path, scan (downsampled), alarms, health, detections metadata, commands, maps, route graphs, missions, parameters, teleop and log upload. The PC backend uses **zenoh-python only** (no rclpy). Peer coordination between AGVs stays inside ROS 2 / rmw_zenoh on the robots.
- **Middleware:** ROS 2 with **`rmw_zenoh` in peer-to-peer mode** (no central router, so the PC is not a single point of failure). Every AGV uses its own namespace: `/agv_<id>/...`.
- **Autonomy on the robot:** maps, the route graph, mission programs, traffic coordination, following, overtaking, docking and safety all run on the AGV. The PC only publishes configuration and monitors.
- **Navigation:** slam_toolbox (mapping), AMCL (localization), robot_localization EKF (wheel odometry + IMU), Nav2 with the **MPPI controller in its Omni motion model**, collision monitor, a range layer for the sonars, and a behaviour-tree-driven route executor.
- **Base driver:** converts `cmd_vel` (vx, vy, ω) into a steering angle and wheel speed per module (swerve inverse kinematics), handles angle wrap (flip the wheel direction instead of turning past 90° where that's shorter), limits steering rate, and slows drive speed during large steering changes.
- **Vision on the AGV:** GStreamer capture from both webcams, YOLO (YOLOv8s/YOLO11s compiled to Hailo HEF) on the AI HAT+, `vision_msgs/Detection2DArray` published per camera, plus a CPU fallback (YOLO nano) when no Hailo device is present. Video goes to the PC over WebRTC (MediaMTX on the AGV, H.264), only while someone is viewing.
- **PC backend:** Python 3.12, FastAPI, **zenoh-python** (no ROS), SQLite (SQLAlchemy + Alembic), REST for commands, WebSocket for telemetry. Packaged with PyInstaller and installed as a **Windows service** (systemd unit on Linux), so logging and monitoring continue when the UI window is closed.
- **Desktop UI (decided): Tauri 2** + React + TypeScript + Vite, Tailwind + shadcn/ui, Zustand (state), TanStack Query (REST), PixiJS (2D map), Recharts (graphs), native WebRTC player, the browser Gamepad API. A real desktop app: own window, kiosk/full-screen option, system tray icon, native notifications for alarms. The UI talks to the backend on `localhost`. An optional setting lets other devices on the LAN open the same UI in a browser.
- **Simulation:** a lightweight pure-Python `fake_agv` (no ROS) that simulates N AGVs speaking the **fleet API**, runs natively on Windows, and is used for UI and backend development. Navigation, traffic and overtaking tests use ROS 2 + Gazebo Harmonic with a swerve AGV model, running in Docker or WSL2.

### Development environment (the user develops on Windows)

- **Natively on Windows:** Tauri app, backend, `fake_agv`, firmware (PlatformIO). Use PowerShell-friendly scripts or cross-platform Python/npm scripts, not bash-only scripts, for these parts.
- **In Docker Desktop (or WSL2 Ubuntu 24.04):** everything under `robot/` (ROS 2 Jazzy build, tests, Gazebo). Provide `robot/docker/dev.Dockerfile` and a compose file so `colcon build` and tests run with one command from Windows. The Pi image is built for arm64 with `docker buildx`.
- If Docker Desktop or WSL2 is not installed, ask the user to install it (give the exact steps) and continue with the Windows-native parts meanwhile.

---

## 4. Repository layout (monorepo)

```
fleet-control/
├─ CLAUDE.md
├─ progress.md
├─ docs/                      # specs: protocols, formats, architecture, runbooks
├─ firmware/agv_mega/         # Arduino Mega (PlatformIO project)
├─ robot/                     # ROS 2 workspace for the AGV
│  ├─ agv_interfaces/         # msgs, srvs, actions (shared with server)
│  ├─ agv_base_driver/        # swerve IK, HubMotorBus (RS485) + mock, Arduino link
│  ├─ agv_agent/              # registration, heartbeat, health, self-test, config store, log sync,
│  │                          #   and the ROS <-> fleet API (Zenoh) bridge
│  ├─ agv_navigation/         # Nav2, slam_toolbox, AMCL, EKF configs
│  ├─ agv_route/              # route graph, mission runner, BT nodes
│  ├─ agv_traffic/            # peer broadcast, zone locks, following, overtaking
│  ├─ agv_vision/             # cameras, Hailo inference, detection rules, WebRTC
│  ├─ agv_bringup/            # launch files, per-robot params
│  └─ docker/                 # Dockerfile and compose for the Pi
├─ fleet_api/                 # shared fleet API schema (Python package + generated TS types)
├─ server/                    # PC backend (FastAPI + zenoh-python, no ROS)
│  └─ fcs_server/ (registry, maps, routes, missions, alarms, params, users, video, logs, api, ws)
├─ ui/                        # Tauri 2 + React app (src-tauri/, src/)
├─ sim/                       # fake_agv, Gazebo worlds and models, scenario scripts
├─ deploy/                    # PC installer (Windows .msi + service; Linux .deb), Pi setup scripts
└─ .github/workflows/         # CI
```

---

## 5. Interfaces and formats to define first (Phase 0)

Write each as a spec in `docs/` **and** as code (ROS msgs, Pydantic models, TypeScript types generated from the backend's OpenAPI schema).

- **Pi ↔ Arduino serial protocol:** COBS-framed binary packets with message ID, payload and CRC16, at 1 Mbaud (fall back to 115200). Down: steering targets, motion enable, light state, heartbeat, config. Up at 50 Hz: steering angles and homing state, bumpers, E-stop states, IMU, battery (INA226), faults. Sonars at their sweep rate. **Arduino watchdog:** if no heartbeat for 200 ms, open the motor contactor and set the lights to the fault state.
- **`HubMotorBus` interface:** `set_speed(id, rpm)`, `get_feedback(id) -> speed, position, current, faults`, `enable/disable`. Implementations: `MockHubMotorBus` (simulated) and `M0601Bus` (stub until the protocol document arrives).
- **ROS messages** (in `agv_interfaces`): `AgvStatus`, `AgvState` (BOOTING, HOMING, IDLE, RUNNING_MISSION, MANUAL, PAUSED, CHARGING, ESTOP, FAULT, OFFLINE), `PeerState` (id, pose, velocity, current lane, next lanes, state, holding locks, loaded flag, timestamp), `ZoneLockRequest/Grant/Release`, `RouteGraph`, `MissionProgram`, `SonarArray`, `SteeringState`, `Alarm` (code, severity, message, suggested fix), `HealthReport`.
- **Route graph format (YAML + msg):** nodes (id, x, y, type: waypoint/station/charger/dock) and lanes (from, to, width_m, direction: one_way/two_way, passing_allowed, speed_limit, lock_zone_id optional). Version and checksum it.
- **Mission program format (YAML + msg):** an ordered list of steps (go_to, wait_s, wait_for_signal, dock, charge_until_pct, loop) plus rules (go charge below X%).
- **Fleet API (Zenoh, MessagePack):** key expressions, message schemas and rates for every AGV ↔ PC exchange; a version field in every message; queries for config download and log upload. Defined once in `fleet_api/` (Pydantic models) and used by the AGV bridge, `fake_agv` and the backend.
- **Backend API:** REST under `/api/v1`, WebSocket `/ws/telemetry` (fan-out of AGV state at 10 Hz), auth with JWT and roles.

---

## 6. Traffic, following and overtaking (on the AGVs, peer to peer)

- **Peer broadcast:** each AGV publishes `PeerState` at 10 Hz on a shared topic; each AGV keeps a table of peers with a 1 s stale timeout.
- **Zone locks (distributed mutex):** lock zones are intersections and no-passing aisles. To enter, an AGV requests the zone; it is granted when no fresh peer holds it or has a higher-priority pending request. Priority: loaded before empty, then lower ID. Locks are **leases** (renewed at 2 Hz, expire after 1.5 s without renewal). **Fail safe:** if an AGV cannot confirm a zone is free (no network or stale peers), it waits at the zone entrance.
- **Following:** if a peer is ahead in the same lane within 3 m, match its speed and keep a gap of 1.5 m plus braking distance.
- **Overtaking:** trigger when the AGV ahead has stopped for more than 10 s, or has been at least 30% slower for more than 5 s. Allowed only if the lane has `passing_allowed`, width ≥ 1.8 m, no oncoming peer in the lane, and no person detected on the passing side. Reserve the passing corridor as a lock; tell the leader (it holds its lane and does not speed up); plan an offset path with MPPI; crab sideways, pass, and merge back when the leader is at least 1.5 m behind; release the lock. Abort and drop back if an oncoming AGV, a person or an obstacle appears.
- **No-passing lane:** queue. If the leader stays stopped for more than 60 s, reroute through the route graph if possible and raise an alarm.
- **Detection rules** (configurable per site from the PC, enforced on the AGV): for example, slow to 0.2 m/s when a person is within 3 m ahead, stop for a forklift. Detection-based rules are **added** to the safety layers and never replace them.
- **PC off:** missions continue. When the PC returns, AGVs upload logs and the UI catches up, without interrupting running missions.
- All thresholds are parameters with these defaults.

---

## 7. Hard safety rules (put these in CLAUDE.md; never violate them)

1. Safety never depends on the PC or the network. The hardware E-stop chain and the Arduino watchdog work without the Pi.
2. The Arduino opens the motor contactor on: bumper hit, a sonar range under the stop distance while moving, Pi heartbeat lost for 200 ms, or an E-stop input.
3. The base driver sends zero speed to the hub motors if no velocity command arrives for 300 ms (manual) or 500 ms (autonomous).
4. A soft E-stop latches. It must be released deliberately from the UI by an engineer or admin, and the AGV never auto-resumes.
5. Manual control: dead-man timeout 300 ms, top speed 0.3 m/s by default, and only one controller per AGV (control lock).
6. Default limits: 0.5 m/s, 0.44 m/s², and steering range from config. No code path may exceed the configured limits.
7. An AGV never enters a lock zone it cannot confirm is free.
8. Every state change and command is written to the audit log with the user and time.
9. Don't write code that bypasses these rules for testing; use the simulator instead.

---

## 8. UI requirements (Tauri app)

- **Design:** dark theme by default (light option), clean industrial dashboard, consistent status colours each paired with an icon (green running, blue idle, amber warning/charging, red fault/E-stop, grey offline), large touch targets, keyboard shortcuts (Space pause selected, Esc stop selected, WASD/QE manual drive). A red **STOP ALL** button is always visible in the top bar. Confirmation dialogs only for dangerous actions.
- **Screens:**
  1. **Fleet Overview:** top bar (site, online count, alarms, user, STOP ALL); left list of AGV cards (name, status, battery, link type and signal, current mission); centre live map (AGVs, paths, lanes, zones, lock state, LiDAR scan toggle); right context panel (speed, mode, mini camera, quick actions); bottom alarm and event drawer.
  2. **AGV Detail:** tabs for live view, cameras (two feeds, detection overlay), telemetry graphs, parameters, diagnostics, logs.
  3. **Manual Drive:** full-screen camera, minimap, virtual joystick and gamepad, crab and spin presets, speed slider, dead-man indicator.
  4. **Map Studio:** start/stop SLAM mapping on an AGV, save the map, draw zones, no-go areas, stations, lanes (width, direction, passing, speed), lock zones; validate; publish to selected AGVs.
  5. **Missions:** build mission programs, assign them to AGVs, see progress.
  6. **Tuning and Calibration:** step-by-step wizards with live plots, save and roll back.
  7. **Diagnostics:** health checklist, fault codes with suggested fixes, self-test, log export.
  8. **Settings:** users and roles, AGV registration, network, LAN browser access toggle, backups.
- Native integration: tray icon, OS notifications for alarms, kiosk mode, launch at login option.
- The UI must handle AGVs going offline and back without crashing or freezing; show stale data clearly.

---

## 9. Phases, tasks and acceptance criteria

Work in this order. Each phase ends with its acceptance criteria verified in simulation (and on hardware where available).

### Phase 0: Foundations
- P0.1 Create `CLAUDE.md`, `progress.md`, the monorepo skeleton, the license placeholder and the `.gitignore`.
- P0.2 Write the specs in `docs/`: architecture, serial protocol, HubMotorBus, ROS interfaces, route graph and mission formats, peer and zone-lock protocol, API.
- P0.3 `fleet_api` package (Pydantic schemas, Zenoh key helpers, MessagePack codec, generated TS types), and the `agv_interfaces` ROS package (all msgs/srvs/actions), built in the robot Docker dev container.
- P0.4 `sim/fake_agv`: N simulated AGVs (kinematic swerve model), pure Python, speaking the fleet API natively on Windows, accepting commands, with configurable faults.
- P0.5 Dev setup and CI: robot dev container + compose; Windows-friendly run scripts; CI with lint (ruff, mypy, eslint, clang-format), colcon build and test (Linux), pytest and vitest, Tauri build on Windows and Linux.
- **Accept:** a clean clone builds on Windows (PC parts) and in the dev container (robot parts); `fake_agv` runs 5 AGVs on Windows; CI is green.

### Phase 1: Single-AGV MVP
- P1.1 Arduino firmware: serial protocol, stepper control with AccelStepper (steps-per-degree from config), homing, steering limits, 8-sonar round robin, bumpers, MPU9250, INA226, E-stop inputs, contactor MOSFET, watchdog, FastLED status patterns, signal tower. Unit-test the protocol and logic natively with PlatformIO.
- P1.2 `agv_base_driver`: swerve inverse and forward kinematics (with tests), steering-rate limiting, Arduino link, HubMotorBus + mock, odometry publishing, timeouts.
- P1.3 `agv_bringup` + Docker image for the Pi: LiDAR driver, EKF, slam_toolbox, AMCL, Nav2 MPPI Omni configuration, collision monitor, sonar range layer.
- P1.4 `agv_agent`: registration, heartbeat, health report, self-test, state machine (BOOTING → HOMING → IDLE …), local config store, and the ROS ↔ fleet API bridge.
- P1.5 Backend skeleton (zenoh-python, no ROS): registry, WebSocket telemetry, REST commands (enable, pause, resume, soft E-stop, speed limit, teleop), SQLite schema, users and JWT auth, audit log; runs on Windows against `fake_agv`.
- P1.6 Tauri app skeleton: layout, design system, Fleet Overview with the live map, AGV cards, Manual Drive with joystick and gamepad, on/off and E-stop controls, speed limits.
- P1.7 Map Studio v1: start SLAM, save and load maps, send a navigation goal.
- **Accept:** in Gazebo (and on one real AGV when available), map a floor, then click a goal in the UI and the AGV reaches it. Manual drive works with the dead-man stop. Soft E-stop latches.

### Phase 2: Multi-AGV and vision
- P2.1 `rmw_zenoh` peer-mode configuration between AGVs, namespaces, fleet API discovery from the PC, wired/Wi-Fi failover in the agent.
- P2.2 `agv_vision`: dual-camera GStreamer capture, Hailo YOLO inference (with CPU fallback), `Detection2DArray`, MediaMTX WebRTC, start the stream only while viewing.
- P2.3 UI: camera panel with detection overlay, multi-AGV live map, alarms drawer, notifications.
- P2.4 Diagnostics v1: fault-code library with suggested fixes, health page, log viewer.
- **Accept:** 3 AGVs (simulated or real) live on one map; video with detections from any one of them; alarms raised and acknowledged.

### Phase 3: Autonomy and traffic
- P3.1 Route graph editor in Map Studio, validation, versioned publish to AGVs, storage on the AGV.
- P3.2 `agv_route`: mission runner and BT nodes (FollowRoute, GoToStation, Dock, ChargeUntil, AcquireZone, ReleaseZone, FollowPeer, Overtake, Reroute), running from the AGV's stored programs.
- P3.3 `agv_traffic`: peer broadcast, zone locks with leases, following controller, overtaking state machine, no-passing queue and reroute.
- P3.4 Battery management and auto-docking (dock marker alignment).
- P3.5 Detection rules engine (configured from the PC, run on the AGV).
- P3.6 Tuning and calibration wizards, parameter versioning and rollback; roles enforced across the UI and API.
- P3.7 Scenario tests in `sim/`: two AGVs meeting at an intersection, a fast AGV catching a slow one in a passing lane (overtakes) and in a no-passing lane (queues), a breakdown in a lane, a person stepping in front.
- **Accept:** 3 AGVs run their mission loops for 8 simulated hours with **the PC process killed**, with no collisions, no deadlocks, and overtaking working where it's allowed. All scenario tests pass.

### Phase 4: Hardening, packaging and pilot
- P4.1 Failure-injection tests: Wi-Fi loss for one or all AGVs, PC off and on, a Pi reboot mid-mission, Arduino disconnect, a stale peer.
- P4.2 Log upload and sync after reconnect; replay of a recorded time window on the map.
- P4.3 Packaging: Windows `.msi` (Tauri app + backend as a Windows service), a Linux `.deb` as a secondary target, a Pi setup script (OS config, Docker, Hailo, udev rules for the serial devices and cameras), backup and restore.
- P4.4 UI polish: empty and loading states, accessibility, performance with 10 AGVs at 10 Hz.
- P4.5 Documentation: operator manual, engineer guide, hardware bring-up checklist, a pilot test plan.
- **Accept:** a fresh PC and a fresh Pi are set up from the docs alone; all failure-injection tests pass in simulation; the pilot checklist is ready.

---

## 10. Engineering standards

- Python: type hints everywhere, ruff + mypy (strict for new modules), pytest. C++ (if used): C++17, clang-format. Firmware: PlatformIO, non-blocking loop, no `delay()` in the main loop. TypeScript: strict mode, eslint, vitest.
- Every module has a README with its purpose, run command and parameters.
- Every parameter has a default, units in its name or docs, and validation.
- No magic numbers in logic; put them in config.
- Prefer existing, maintained packages (Nav2, slam_toolbox, robot_localization, rplidar_ros, MediaMTX) over writing your own.
- Secrets and site-specific settings go in config files that are not committed (with committed `.example` versions).

---

## 11. progress.md template (create it exactly like this, then keep it current)

```markdown
# progress.md — Fleet Control Station

_Last updated: <date time> by Claude Code session <n>_

## Current phase
Phase <n>: <name>

## In progress
- Task: <ID> <name>
- Exact next step: <file / command / what to write next>
- Notes: <anything needed to resume>

## Done
- [x] P0.1 ... (commit <hash>)

## Next up
- [ ] <ID> <name>

## Decisions log
- <date>: <decision> — <why>

## Blockers / needs human
- <item> — <what is needed, from whom>

## Hardware tests pending
- <item> — <how to test on the real AGV>

## How to run (keep current)
- Sim: <command>
- Backend: <command>
- UI: <command>
- Tests: <command>
```

---

## 12. Start now

If `progress.md` exists, resume from it. If not, begin with P0.1. Keep going task by task, updating `progress.md` and committing after each one. When you reach the end of a phase, verify its acceptance criteria, write a short phase summary in `progress.md`, and continue to the next phase.
