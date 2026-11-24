# progress.md — Fleet Control Station

_Last updated: 2026-11-24 by Claude Code session 3_

## Current phase
Phase 0: Foundations

## In progress
- Task: P1.1 Arduino firmware (PlatformIO, native unit tests on Windows) — next Windows-native task. Phase 0 acceptance still waits on Docker Desktop + a GitHub remote.
- Exact next step: `.\.venv\Scripts\python.exe -m pip install platformio`; create firmware/agv_mega/platformio.ini (envs `mega` = atmelavr megaatmega2560, `native` for unit tests), lib/protocol (COBS + CRC16-CCITT-FALSE + message structs from docs/serial_protocol.md, check value 0x29B1), lib/safety (contactor/watchdog logic as pure functions), test/test_protocol + test/test_safety, then the hardware layer (AccelStepper, FastLED, sensors) with pins in include/pins.h as TODO(hardware). Add the firmware CI job.
- If Docker gets installed first: run `.\scripts\robot.ps1 test`, fix findings, mark P0.3b + P0.5 robot part done.
- Notes: Python packages use src/ layout (see decisions). The UI (P1.6) consumes the backend's OpenAPI at /api/v1/openapi.json.
- Notes: Git 2.56 + Python 3.12.10 installed via winget (user scope). Node LTS install (machine scope) attempted. Repo-local git identity set. In a fresh shell refresh PATH: `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')`

## Done
- [x] P0.1 Monorepo skeleton, CLAUDE.md, progress.md, LICENSE placeholder, .gitignore, .gitattributes, module READMEs, docs/dev_setup_windows.md
- [x] P0.2 Specs: docs/architecture, serial_protocol, hub_motor_bus, ros_interfaces, route_graph_format, mission_format, traffic_protocol, fleet_api, backend_api
- [x] P0.3a fleet_api: keys, models (v1), MessagePack codec, route graph + mission formats with validation and checksums, safety limits, zenoh session helper, TS generator (ui/src/generated/fleet_api.ts). 46 tests incl. real Zenoh loopback pub/sub + query; ruff + mypy strict clean.
- [x] P0.4 sim/fake_agv: N swerve AGVs on the fleet API (state machine, latched E-stop, control lock + dead-man, limits, mission runner + charge rule, goto, synthetic scan/sonar, health, alarms, events, logs, config put/get with versions + checksums, scheduled faults incl. comm_drop). 20 tests incl. 5 AGVs over real Zenoh; ruff + mypy strict clean. CLI smoke run: 5 AGVs at 9.9 Hz status, missions running.
- [~] P0.3b agv_interfaces: 18 msgs, 7 srvs, 3 actions + package.xml/CMakeLists written; passes the static checker (scripts/check_ros_interfaces.py, 12 tests). **colcon build not yet run** (no Docker) — not done until it builds.
- [~] P0.5 Dev setup + CI: scripts/setup.ps1, test.ps1 (same checks as CI), sim.ps1, robot.ps1; .github/workflows/ci.yml (Python on windows+ubuntu, robot colcon in the dev image); robot/docker dev.Dockerfile + compose.yaml + colcon.sh; .dockerignore. Windows part verified (test.ps1: 81 tests, ruff/format/mypy clean). **Unverified:** dev image build + colcon (no Docker), CI run (no GitHub remote). UI/firmware CI jobs get added in P1.1/P1.6.
- [x] P1.5 Backend skeleton (server/, fcs_server): settings (defaults < TOML < FCS_* env), SQLite + Alembic (users, audit_log, agvs, alarms, events; migration-vs-model test), argon2 + JWT (>= 32-byte secret, generated on first start), roles, Zenoh fleet link (status/info/alarm/event/streams + liveliness, commands, STOP ALL broadcast, PC heartbeat), registry with stale/offline, REST /api/v1 (auth, users, agvs, commands, control lock, stop-all, alarms + ack, audit, events), WS /ws/telemetry (coalesced 10 Hz, bounded event queues, stream subscriptions) and /ws/teleop (lock holder only, clamped to manual limit), audit of every command/denial/login/AGV state change. 22 tests, incl. 9 integration tests with 3 fake AGVs over real Zenoh (E-stop latch + engineer release, clamped limits, audit, alarms + ack, telemetry WS, manual drive + dead-man, offline/online, STOP ALL); suite repeated 5x, stable. Live smoke run of `python -m fcs_server` against `python -m fake_agv` OK. Not yet: Windows service (P4.3), maps/routes/missions/params/logs/video endpoints (later tasks), TS types from OpenAPI (P1.6).

## Next up
- [ ] Phase 0 acceptance: clean clone builds on Windows (done: setup.ps1 + test.ps1) and in the dev container (pending Docker); fake_agv runs 5 AGVs on Windows (done); CI green (pending remote)
- [ ] P1.1 Arduino firmware (PlatformIO native tests, can start now)
- [ ] P1.6 Tauri app skeleton (needs Node + Rust + VS Build Tools)
- [ ] P1.2–P1.4 robot packages (need Docker)

## Decisions log
- 2026-11-24: PC side is Windows-native with NO ROS. Backend + Tauri app + fake_agv run natively on Windows; backend talks to AGVs only through the ROS-free fleet API over Zenoh (zenoh-python, MessagePack) defined in `fleet_api/`. ROS 2 Jazzy is used only under `robot/`, built/tested in a Docker dev container (or WSL2 Ubuntu 24.04), never on Windows directly. PC installer is a Windows .msi with the backend as a Windows service (Linux .deb secondary). — User develops on Windows; keeps the PC free of ROS and makes the PC a thin, replaceable client of the fleet.
- 2026-11-24: Zone locks are decentralised with acks + majority quorum (docs/traffic_protocol.md §2) — plain "nobody fresh holds it" is unsafe under network partitions; stale peers block instead of being ignored.
- 2026-11-24: Fleet API commands use one queryable per AGV (`fcs/agv/<id>/cmd`) with a command enum; config/logs/video are separate queryables. AGV id is an int 1–999, key segment zero-padded to 2 digits.
- 2026-11-24: Python packages use the src/ layout (`fleet_api/src/fleet_api`, `sim/fake_agv/src/fake_agv`) — with a flat layout the project folder `fleet_api/` shadowed the editable install as a namespace package whenever a command ran from the repo root (`ImportError ... unknown location`). Regression test: sim/fake_agv/tests/test_cli.py.
- 2026-11-24: ROS interface files are statically checked on Windows/CI by scripts/check_ros_interfaces.py so mistakes surface before the Docker build.
- 2026-11-24: Backend teleop runs over WebSocket `/ws/teleop/{id}`, not REST: 20 Hz input, control lock checked per message, velocities clamped to the manual limit on the PC too (rule 6, defence in depth); the AGV's 300 ms dead-man remains the safety mechanism.
- 2026-11-24: Backend writes telemetry-driven rows (alarms, events, AGV records) on one writer thread; audit rows for commands are written synchronously before the HTTP reply (rule 8).
- 2026-11-24: Repository root is the working folder `D:\Control Software` (the `fleet-control/` of the master prompt) — so CLAUDE.md is picked up automatically by every session.

## Blockers / needs human
- Docker Desktop not installed — needed for everything under `robot/` (P0.3 agv_interfaces build, P1.2–P1.4, Gazebo). Install steps were given to the user in session 1.
- No git remote — CI (.github/workflows/ci.yml) has never run. User: create a GitHub repository and push (`git remote add origin <url>; git push -u origin main`) when ready.
- Node.js LTS not installed (the admin prompt for the machine-wide installer was cancelled in session 1) — needed from P1.6 (UI) and for eslint/vitest in CI locally. User: run `winget install --id OpenJS.NodeJS.LTS -e` and accept the admin prompt. Rust (`winget install --id Rustlang.Rustup -e`) + VS 2022 Build Tools (C++ workload) are needed for Tauri too (see docs/dev_setup_windows.md).
- M0601 hub motor RS485 protocol document — needed for `M0601Bus` (team / motor vendor).

## Hardware tests pending
- (none yet)

## How to run (keep current)
- Sim: `.\scripts\sim.ps1` (= `python -m fake_agv --count 5 --auto-start`; see sim/fake_agv/README.md for faults)
- Backend: `.\scripts\backend.ps1` (with `.\scripts\sim.ps1` running); API docs http://127.0.0.1:8470/api/v1/docs
- UI: (P1.6)
- Setup: `.\scripts\setup.ps1` (creates .venv, installs fleet_api + fake_agv editable)
- Tests: `.\scripts\test.ps1` (ruff, ruff format, mypy, pytest for all Python parts + interface check)
- Robot: `.\scripts\robot.ps1 test` (needs Docker Desktop)
