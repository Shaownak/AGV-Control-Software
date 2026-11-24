# progress.md — Fleet Control Station

_Last updated: 2026-11-24 by Claude Code session 2_

## Current phase
Phase 0: Foundations

## In progress
- Task: Phase 0 acceptance is blocked on Docker Desktop (robot build) and a GitHub remote (CI green). Meanwhile continue with Windows-native Phase 1 work: P1.5 backend skeleton (FastAPI + zenoh-python against fake_agv).
- Exact next step: when Docker is installed run `.\scripts\robot.ps1 test` (builds fcs/robot-dev:jazzy, colcon build + test of agv_interfaces) and fix anything it finds; then mark P0.3b + P0.5 robot part done. Otherwise start P1.5: create server/pyproject.toml + server/src/fcs_server/ (config, fleet registry over zenoh, REST /api/v1, WS /ws/telemetry, SQLite + Alembic, JWT auth, audit log).
- Notes: P1.1–P1.4 are robot/firmware tasks; P1.1 needs PlatformIO (`pip install platformio`, native Windows) and can run before Docker. Python packages use src/ layout (see decisions).
- Notes: Git 2.56 + Python 3.12.10 installed via winget (user scope). Node LTS install (machine scope) attempted. Repo-local git identity set. In a fresh shell refresh PATH: `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')`

## Done
- [x] P0.1 Monorepo skeleton, CLAUDE.md, progress.md, LICENSE placeholder, .gitignore, .gitattributes, module READMEs, docs/dev_setup_windows.md
- [x] P0.2 Specs: docs/architecture, serial_protocol, hub_motor_bus, ros_interfaces, route_graph_format, mission_format, traffic_protocol, fleet_api, backend_api
- [x] P0.3a fleet_api: keys, models (v1), MessagePack codec, route graph + mission formats with validation and checksums, safety limits, zenoh session helper, TS generator (ui/src/generated/fleet_api.ts). 46 tests incl. real Zenoh loopback pub/sub + query; ruff + mypy strict clean.
- [x] P0.4 sim/fake_agv: N swerve AGVs on the fleet API (state machine, latched E-stop, control lock + dead-man, limits, mission runner + charge rule, goto, synthetic scan/sonar, health, alarms, events, logs, config put/get with versions + checksums, scheduled faults incl. comm_drop). 20 tests incl. 5 AGVs over real Zenoh; ruff + mypy strict clean. CLI smoke run: 5 AGVs at 9.9 Hz status, missions running.
- [~] P0.3b agv_interfaces: 18 msgs, 7 srvs, 3 actions + package.xml/CMakeLists written; passes the static checker (scripts/check_ros_interfaces.py, 12 tests). **colcon build not yet run** (no Docker) — not done until it builds.
- [~] P0.5 Dev setup + CI: scripts/setup.ps1, test.ps1 (same checks as CI), sim.ps1, robot.ps1; .github/workflows/ci.yml (Python on windows+ubuntu, robot colcon in the dev image); robot/docker dev.Dockerfile + compose.yaml + colcon.sh; .dockerignore. Windows part verified (test.ps1: 81 tests, ruff/format/mypy clean). **Unverified:** dev image build + colcon (no Docker), CI run (no GitHub remote). UI/firmware CI jobs get added in P1.1/P1.6.

## Next up
- [ ] Phase 0 acceptance: clean clone builds on Windows (done: setup.ps1 + test.ps1) and in the dev container (pending Docker); fake_agv runs 5 AGVs on Windows (done); CI green (pending remote)
- [ ] P1.5 Backend skeleton (Windows-native, can start now)
- [ ] P1.1 Arduino firmware (PlatformIO native tests, can start now)
- [ ] P1.6 Tauri app skeleton (needs Node + Rust + VS Build Tools)
- [ ] P1.2–P1.4 robot packages (need Docker)

## Decisions log
- 2026-11-24: PC side is Windows-native with NO ROS. Backend + Tauri app + fake_agv run natively on Windows; backend talks to AGVs only through the ROS-free fleet API over Zenoh (zenoh-python, MessagePack) defined in `fleet_api/`. ROS 2 Jazzy is used only under `robot/`, built/tested in a Docker dev container (or WSL2 Ubuntu 24.04), never on Windows directly. PC installer is a Windows .msi with the backend as a Windows service (Linux .deb secondary). — User develops on Windows; keeps the PC free of ROS and makes the PC a thin, replaceable client of the fleet.
- 2026-11-24: Zone locks are decentralised with acks + majority quorum (docs/traffic_protocol.md §2) — plain "nobody fresh holds it" is unsafe under network partitions; stale peers block instead of being ignored.
- 2026-11-24: Fleet API commands use one queryable per AGV (`fcs/agv/<id>/cmd`) with a command enum; config/logs/video are separate queryables. AGV id is an int 1–999, key segment zero-padded to 2 digits.
- 2026-11-24: Python packages use the src/ layout (`fleet_api/src/fleet_api`, `sim/fake_agv/src/fake_agv`) — with a flat layout the project folder `fleet_api/` shadowed the editable install as a namespace package whenever a command ran from the repo root (`ImportError ... unknown location`). Regression test: sim/fake_agv/tests/test_cli.py.
- 2026-11-24: ROS interface files are statically checked on Windows/CI by scripts/check_ros_interfaces.py so mistakes surface before the Docker build.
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
- Backend: (P1.5)
- UI: (P1.6)
- Setup: `.\scripts\setup.ps1` (creates .venv, installs fleet_api + fake_agv editable)
- Tests: `.\scripts\test.ps1` (ruff, ruff format, mypy, pytest for all Python parts + interface check)
- Robot: `.\scripts\robot.ps1 test` (needs Docker Desktop)
