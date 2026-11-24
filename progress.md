# progress.md — Fleet Control Station

_Last updated: 2026-11-24 by Claude Code session 1_

## Current phase
Phase 0: Foundations

## In progress
- Task: P0.5 Dev setup and CI (Windows-native part first): Windows run scripts (scripts/*.ps1), GitHub Actions for fleet_api + fake_agv (ruff, mypy, pytest on windows-latest + ubuntu-latest), robot dev.Dockerfile + compose (written now, verified once Docker Desktop is installed)
- Exact next step: create scripts/setup.ps1 + scripts/test.ps1, .github/workflows/ci.yml, robot/docker/dev.Dockerfile + robot/docker/compose.yaml
- Notes: Git 2.56 + Python 3.12.10 installed via winget (user scope). Node LTS install (machine scope) attempted. Repo-local git identity set. In a fresh shell refresh PATH: `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')`

## Done
- [x] P0.1 Monorepo skeleton, CLAUDE.md, progress.md, LICENSE placeholder, .gitignore, .gitattributes, module READMEs, docs/dev_setup_windows.md
- [x] P0.2 Specs: docs/architecture, serial_protocol, hub_motor_bus, ros_interfaces, route_graph_format, mission_format, traffic_protocol, fleet_api, backend_api
- [x] P0.3a fleet_api: keys, models (v1), MessagePack codec, route graph + mission formats with validation and checksums, safety limits, zenoh session helper, TS generator (ui/src/generated/fleet_api.ts). 46 tests incl. real Zenoh loopback pub/sub + query; ruff + mypy strict clean.
- [x] P0.4 sim/fake_agv: N swerve AGVs on the fleet API (state machine, latched E-stop, control lock + dead-man, limits, mission runner + charge rule, goto, synthetic scan/sonar, health, alarms, events, logs, config put/get with versions + checksums, scheduled faults incl. comm_drop). 20 tests incl. 5 AGVs over real Zenoh; ruff + mypy strict clean. CLI smoke run: 5 AGVs at 9.9 Hz status, missions running.

## Next up
- [ ] P0.3b agv_interfaces ROS package (needs Docker dev container)
- [ ] P0.5 Dev container + compose, Windows run scripts, CI

## Decisions log
- 2026-11-24: PC side is Windows-native with NO ROS. Backend + Tauri app + fake_agv run natively on Windows; backend talks to AGVs only through the ROS-free fleet API over Zenoh (zenoh-python, MessagePack) defined in `fleet_api/`. ROS 2 Jazzy is used only under `robot/`, built/tested in a Docker dev container (or WSL2 Ubuntu 24.04), never on Windows directly. PC installer is a Windows .msi with the backend as a Windows service (Linux .deb secondary). — User develops on Windows; keeps the PC free of ROS and makes the PC a thin, replaceable client of the fleet.
- 2026-11-24: Zone locks are decentralised with acks + majority quorum (docs/traffic_protocol.md §2) — plain "nobody fresh holds it" is unsafe under network partitions; stale peers block instead of being ignored.
- 2026-11-24: Fleet API commands use one queryable per AGV (`fcs/agv/<id>/cmd`) with a command enum; config/logs/video are separate queryables. AGV id is an int 1–999, key segment zero-padded to 2 digits.
- 2026-11-24: Repository root is the working folder `D:\Control Software` (the `fleet-control/` of the master prompt) — so CLAUDE.md is picked up automatically by every session.

## Blockers / needs human
- Docker Desktop not installed — needed for everything under `robot/` (P0.3 agv_interfaces build, P1.2–P1.4, Gazebo). Install steps were given to the user in session 1.
- Node.js LTS not installed (the admin prompt for the machine-wide installer was cancelled in session 1) — needed from P1.6 (UI) and for eslint/vitest in CI locally. User: run `winget install --id OpenJS.NodeJS.LTS -e` and accept the admin prompt. Rust (`winget install --id Rustlang.Rustup -e`) + VS 2022 Build Tools (C++ workload) are needed for Tauri too (see docs/dev_setup_windows.md).
- M0601 hub motor RS485 protocol document — needed for `M0601Bus` (team / motor vendor).

## Hardware tests pending
- (none yet)

## How to run (keep current)
- Sim: `.\.venv\Scripts\python.exe -m fake_agv --count 5 --auto-start` (see sim/fake_agv/README.md for faults)
- Backend: (P1.5)
- UI: (P1.6)
- Tests: `.\.venv\Scripts\python.exe -m pytest fleet_api` (root venv `.venv`, Python 3.12; create with `python -m venv .venv` then `pip install -e "fleet_api[dev,zenoh]"`)
