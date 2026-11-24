# progress.md — Fleet Control Station

_Last updated: 2026-11-24 by Claude Code session 5_

## Current phase
Phase 0: Foundations (acceptance blocked on Docker + GitHub remote); Windows-native Phase 1 work continues.

## In progress
- Installed in session 6: Node.js 26.13.1 LTS + npm 11.20, Rust 1.100 (rustup, stable-x86_64-pc-windows-msvc), VS 2022 Build Tools (MSVC 14.44, Windows SDK 10.0.26100; a Rust hello-world builds and links), WSL (`wsl --install --no-distribution`), Docker Desktop 29.9.3. **Docker is not usable yet:** needs a reboot (WSL2/VM platform features) and the user in the local `docker-users` group (empty after the silent install). Then start Docker Desktop once and run `.\scripts\robot.ps1 test`.
- Task: none open. Next Windows-native candidate: a Python codec of the Pi <-> Arduino serial protocol (for agv_base_driver, P1.2) mirroring firmware/agv_mega/lib/fcs_protocol with shared test vectors — pure Python, testable on Windows. P1.6 UI (Tauri) can start now: Node, Rust and the MSVC Build Tools are installed. P1.2–P1.4 need Docker running.
- Exact next step: if Docker is installed, run `.\scripts\robot.ps1 test`, fix findings, mark P0.3b + P0.5 robot part done. Otherwise ask the user which task to take.
- Notes: Python packages use src/ layout (see decisions). The UI (P1.6) consumes the backend's OpenAPI at /api/v1/openapi.json.
- Notes: Git 2.56 + Python 3.12.10 + WinLibs GCC 16.2 installed via winget (user scope). Node LTS install (machine scope) was cancelled. Repo-local git identity set. In a fresh shell refresh PATH: `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')` (scripts/test.ps1 does this itself).

## Done
- [x] P0.1 Monorepo skeleton, CLAUDE.md, progress.md, LICENSE placeholder, .gitignore, .gitattributes, module READMEs, docs/dev_setup_windows.md
- [x] P0.2 Specs: docs/architecture, serial_protocol, hub_motor_bus, ros_interfaces, route_graph_format, mission_format, traffic_protocol, fleet_api, backend_api
- [x] P0.3a fleet_api: keys, models (v1), MessagePack codec, route graph + mission formats with validation and checksums, safety limits, zenoh session helper, TS generator (ui/src/generated/fleet_api.ts). 46 tests incl. real Zenoh loopback pub/sub + query; ruff + mypy strict clean.
- [x] P0.4 sim/fake_agv: N swerve AGVs on the fleet API (state machine, latched E-stop, control lock + dead-man, limits, mission runner + charge rule, goto, synthetic scan/sonar, health, alarms, events, logs, config put/get with versions + checksums, scheduled faults incl. comm_drop). 23 tests incl. 5 AGVs over real Zenoh; ruff + mypy strict clean.
- [~] P0.3b agv_interfaces: 18 msgs, 7 srvs, 3 actions + package.xml/CMakeLists written; passes the static checker (scripts/check_ros_interfaces.py, 12 tests). **colcon build not yet run** (no Docker) — not done until it builds.
- [~] P0.5 Dev setup + CI: scripts/setup.ps1, test.ps1 (same checks as CI), sim.ps1, backend.ps1, robot.ps1; .github/workflows/ci.yml (Python on windows+ubuntu, firmware, robot colcon in the dev image); robot/docker dev.Dockerfile + compose.yaml + colcon.sh; .dockerignore. Windows part verified. **Unverified:** dev image build + colcon (no Docker), CI run (no GitHub remote). UI CI job gets added in P1.6.
- [x] P1.5 Backend skeleton (server/, fcs_server): settings (defaults < TOML < FCS_* env), SQLite + Alembic, argon2 + JWT, roles, Zenoh fleet link, registry with stale/offline, REST /api/v1 (auth, users, agvs, commands, control lock, stop-all, alarms + ack, audit, events), WS /ws/telemetry and /ws/teleop, full audit. 22 tests incl. 9 integration tests with 3 fake AGVs over real Zenoh; repeated 5x, stable. Not yet: Windows service (P4.3), maps/routes/missions/params/logs/video endpoints, TS types from OpenAPI (P1.6).
- [x] P1.1 Arduino firmware — **DONE (sim) – needs hardware test**. firmware/agv_mega (PlatformIO): lib/fcs_protocol (COBS, CRC16-CCITT-FALSE, frames, all 16 messages), lib/fcs_logic (contactor/fault/watchdog logic, config store with required keys, steering maths + zig-zag homing, non-blocking sonar scheduler, safety debounce, lights + tower, MPU9250/INA226 conversions), src/ (non-blocking main loop, AccelStepper, FastLED, I2C sensors, port-K pin-change sonar timing, AVR watchdog 120 ms). 41 native Unity tests (13 protocol, 14 safety, 14 logic incl. homing on a simulated axis) with -Wall -Wextra -Werror; `pio run -e mega` and `-e mega_115200` build with no warnings in our code (RAM 28.7 %, flash 12.3 %); clang-format clean. CI job + test.ps1 step added. Pin map is a proposal (TODO(hardware)).
- [~] P1.7 Map Studio v1 — **backend part done**; UI part comes with P1.6, real SLAM with P1.3/P1.4. fleet_api.maps.MapDoc (ROS map_server conventions, 8-bit gray PNG, checksum over meta + image hash, stdlib PNG encoder) + TS types; fake_agv simulated SLAM (map of the hall walls on stop_mapping), map PUT/ACTIVATE, status map_id; backend: migration 0002 (map_versions with the PNG in the DB, doc_versions for route graphs + missions, publications), documents.py (PC-owned versions + checksums, Pillow normalization to 8-bit gray, free-space check of graph nodes and goals against the map, parallel publish with per-AGV results + optional activate), api/plans.py (maps incl. image/import/publish, mapping start/stop that downloads + stores the map, route graphs + missions with validate / versioned save with base_version 409 / publish / force rollback, AGV config listing, navigation goal). Fixed in fake_agv: an older route graph rejected without `force` was still activated (regression test). Tests: fleet_api 51, fake_agv 27, server 34 (11 new: 4 offline, 7 integration over Zenoh); server suite repeated 3x, stable.

## Next up
- [ ] Phase 0 acceptance: clean clone builds on Windows (done) and in the dev container (pending Docker); fake_agv runs 5 AGVs on Windows (done); CI green (pending remote)
- [ ] P1.7 UI part (Map Studio screen) with P1.6
- [ ] P1.6 Tauri app skeleton (needs Node + Rust + VS Build Tools)
- [ ] P1.2–P1.4 robot packages (need Docker); P1.2 needs a Python codec of the serial protocol matching lib/fcs_protocol

## Decisions log
- 2026-11-24: PC side is Windows-native with NO ROS. Backend + Tauri app + fake_agv run natively on Windows; backend talks to AGVs only through the ROS-free fleet API over Zenoh (zenoh-python, MessagePack) defined in `fleet_api/`. ROS 2 Jazzy is used only under `robot/`, built/tested in a Docker dev container (or WSL2 Ubuntu 24.04), never on Windows directly. PC installer is a Windows .msi with the backend as a Windows service (Linux .deb secondary). — User develops on Windows; keeps the PC free of ROS and makes the PC a thin, replaceable client of the fleet.
- 2026-11-24: Zone locks are decentralised with acks + majority quorum (docs/traffic_protocol.md §2) — plain "nobody fresh holds it" is unsafe under network partitions; stale peers block instead of being ignored.
- 2026-11-24: Fleet API commands use one queryable per AGV (`fcs/agv/<id>/cmd`) with a command enum; config/logs/video are separate queryables. AGV id is an int 1–999, key segment zero-padded to 2 digits.
- 2026-11-24: Python packages use the src/ layout (`fleet_api/src/fleet_api`, `sim/fake_agv/src/fake_agv`) — with a flat layout the project folder `fleet_api/` shadowed the editable install as a namespace package whenever a command ran from the repo root (`ImportError ... unknown location`). Regression test: sim/fake_agv/tests/test_cli.py.
- 2026-11-24: ROS interface files are statically checked on Windows/CI by scripts/check_ros_interfaces.py so mistakes surface before the Docker build.
- 2026-11-24: Backend teleop runs over WebSocket `/ws/teleop/{id}`, not REST: 20 Hz input, control lock checked per message, velocities clamped to the manual limit on the PC too (rule 6, defence in depth); the AGV's 300 ms dead-man remains the safety mechanism.
- 2026-11-24: Backend writes telemetry-driven rows (alarms, events, AGV records) on one writer thread; audit rows for commands are written synchronously before the HTTP reply (rule 8).
- 2026-11-24: Firmware keeps every decision in portable lib/ code (native-tested); src/ is hardware glue. Native tests use WinLibs GCC on Windows (PlatformIO `native` needs a host compiler); clang-format comes from the PyPI wheel so Windows and CI use the same version.
- 2026-11-24: Firmware config keys that depend on hardware (steps/deg, steering limits, home offsets, sonar mounting angles) are *required*: until the Pi sends them after boot, CONFIG_INVALID keeps the contactor open and homing is refused, so placeholder defaults can never move the robot. Added keys 14–27 to docs/serial_protocol.md.
- 2026-11-24: Sonar stop semantics: translating -> sonars within ±60° (`sonar_cone_cdeg`) of travel; spinning in place -> all sonars; reading 0 = obstacle; no complete sweep for 1 s while moving -> SONAR_STOP. No heartbeat since boot opens the contactor without latching HEARTBEAT_LOST. Stepper drivers are disabled while an E-stop input is active.
- 2026-11-24: Homing uses an expanding zig-zag around the start angle (±10°, ±20° … ≤ `home_search_cdeg`) and references on the sensor edge approached in the negative direction — minimal travel because the steering range is limited by the hub-motor cable, and a repeatable reference.
- 2026-11-24: Maps travel as fleet_api MapDoc (8-bit grayscale PNG + ROS map_server metadata; free_thresh 0.196 so unknown cells are not free) and are stored in the PC database, one row per version. The PC owns version numbers for maps, route graphs and missions (latest + 1 on every save, checksum recomputed); AGVs keep the PC version and refuse older ones unless `force`.
- 2026-11-24: Route graphs and missions may be saved as invalid drafts (the reply carries the validation); publishing re-validates and refuses invalid documents. Graph nodes and pose goals must lie on free cells of the referenced map when the PC has it; otherwise goals are allowed with a warning (the AGV planner still checks).
- 2026-11-24: Repository root is the working folder `D:\Control Software` (the `fleet-control/` of the master prompt) — so CLAUDE.md is picked up automatically by every session.

## Blockers / needs human
- Docker Desktop installed (session 6) but not running yet — user must (1) add their account to `docker-users` in an admin PowerShell, (2) reboot, (3) start Docker Desktop and accept its terms. Needed for everything under `robot/` (P0.3b agv_interfaces build, P1.2–P1.4, Gazebo).
- No git remote — CI (.github/workflows/ci.yml) has never run. User: create a GitHub repository and push (`git remote add origin <url>; git push -u origin main`) when ready.
- M0601 hub motor RS485 protocol document — needed for `M0601Bus` (team / motor vendor).
- Arduino wiring diagram / pin map — firmware/agv_mega/include/pins.h is a proposal. Also needed: how the E-stop state is sensed (aux contact/opto, polarity), bumper switch type (NO/NC), TB6600 ENA wiring, level interface for the 6–36 V inductive sensors, contactor MOSFET gate pull-down (must exist), WS2812B LED count, INA226 shunt value. (Electrical/hardware team.)
- Mechanical measurements: steps/deg (TB6600 microstep DIP setting), steering limits from the hub-motor cable, homing sensor offsets, sonar mounting angles, distance between the two hub modules (track). (Mechanical team; sent by the Pi as firmware config.)

## Hardware tests pending
- P1.1 firmware bench test — flash `pio run -e mega -t upload`; with a USB-serial test script: HELLO/HELLO_ACK, all CONFIG keys (CONFIG_INVALID clears), heartbeat at 20 Hz then stop it -> contactor opens within 200 ms and lights go to fault; E-stop and each bumper open the contactor and latch until FAULT_CLEAR + MOTION_ENABLE; sonar ranges plausible for each of the 8 sensors and SONAR_STOP while "moving" toward an obstacle; homing of both modules from several start angles (ends straight ahead, never beyond the cable range); IMU and battery readings plausible; LED patterns and tower; `crc_errors` stays near 0 at 1 Mbaud with the LED strip animating; pull the USB cable / hang the loop -> MCU watchdog resets with the contactor open.

## How to run (keep current)
- Setup: `.\scripts\setup.ps1` (creates .venv; installs fleet_api, fake_agv, server, PlatformIO, clang-format)
- Sim: `.\scripts\sim.ps1` (= `python -m fake_agv --count 5 --auto-start`; see sim/fake_agv/README.md for faults)
- Backend: `.\scripts\backend.ps1` (with `.\scripts\sim.ps1` running); API docs http://127.0.0.1:8470/api/v1/docs
- Firmware: `cd firmware\agv_mega; ..\..\.venv\Scripts\pio.exe test -e native` / `pio run -e mega`
- UI: (P1.6)
- Tests: `.\scripts\test.ps1` (all Python parts, interface check, firmware format + native tests + Mega build)
- Robot: `.\scripts\robot.ps1 test` (needs Docker Desktop)
