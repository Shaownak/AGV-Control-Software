# progress.md — Fleet Control Station

_Last updated: 2026-11-24 by Claude Code session 1_

## Current phase
Phase 0: Foundations

## In progress
- Task: P0.4 sim/fake_agv — N simulated swerve AGVs, pure Python, fleet API over Zenoh, commands, faults
- Exact next step: create sim/fake_agv/ package (pyproject, kinematics.py, agv.py state machine, node.py zenoh I/O, __main__.py CLI) + tests
- Notes: Git 2.56 + Python 3.12.10 installed via winget (user scope). Node LTS install (machine scope) attempted. Repo-local git identity set. In a fresh shell refresh PATH: `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')`

## Done
- [x] P0.1 Monorepo skeleton, CLAUDE.md, progress.md, LICENSE placeholder, .gitignore, .gitattributes, module READMEs, docs/dev_setup_windows.md
- [x] P0.2 Specs: docs/architecture, serial_protocol, hub_motor_bus, ros_interfaces, route_graph_format, mission_format, traffic_protocol, fleet_api, backend_api
- [x] P0.3a fleet_api: keys, models (v1), MessagePack codec, route graph + mission formats with validation and checksums, safety limits, zenoh session helper, TS generator (ui/src/generated/fleet_api.ts). 46 tests incl. real Zenoh loopback pub/sub + query; ruff + mypy strict clean.

## Next up
- [ ] P0.3b agv_interfaces ROS package (needs Docker dev container)
- [ ] P0.4 sim/fake_agv (pure Python, fleet API, N AGVs, faults)
- [ ] P0.5 Dev container + compose, Windows run scripts, CI

## Decisions log
- 2026-11-24: PC side is Windows-native with NO ROS. Backend + Tauri app + fake_agv run natively on Windows; backend talks to AGVs only through the ROS-free fleet API over Zenoh (zenoh-python, MessagePack) defined in `fleet_api/`. ROS 2 Jazzy is used only under `robot/`, built/tested in a Docker dev container (or WSL2 Ubuntu 24.04), never on Windows directly. PC installer is a Windows .msi with the backend as a Windows service (Linux .deb secondary). — User develops on Windows; keeps the PC free of ROS and makes the PC a thin, replaceable client of the fleet.
- 2026-11-24: Zone locks are decentralised with acks + majority quorum (docs/traffic_protocol.md §2) — plain "nobody fresh holds it" is unsafe under network partitions; stale peers block instead of being ignored.
- 2026-11-24: Fleet API commands use one queryable per AGV (`fcs/agv/<id>/cmd`) with a command enum; config/logs/video are separate queryables. AGV id is an int 1–999, key segment zero-padded to 2 digits.
- 2026-11-24: Repository root is the working folder `D:\Control Software` (the `fleet-control/` of the master prompt) — so CLAUDE.md is picked up automatically by every session.

## Blockers / needs human
- Docker Desktop not installed — needed for everything under `robot/` (P0.3 agv_interfaces build, P1.2–P1.4, Gazebo). Install steps were given to the user in session 1.
- M0601 hub motor RS485 protocol document — needed for `M0601Bus` (team / motor vendor).

## Hardware tests pending
- (none yet)

## How to run (keep current)
- Sim: (P0.4)
- Backend: (P1.5)
- UI: (P1.6)
- Tests: `.\.venv\Scripts\python.exe -m pytest fleet_api` (root venv `.venv`, Python 3.12; create with `python -m venv .venv` then `pip install -e "fleet_api[dev,zenoh]"`)
