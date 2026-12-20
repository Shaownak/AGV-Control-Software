# CLAUDE.md — Fleet Control Station (FCS)

Fleet control for up to 10+ industrial swerve-drive AGVs (Raspberry Pi 5 + Arduino Mega each).
AGVs are fully autonomous and keep working with the PC off. The PC (Windows) builds maps,
routes and missions, monitors, shows cameras, drives manually, tunes and troubleshoots.

**Session protocol:** read this file and `progress.md` first; resume the "In progress" task;
small tasks; after each: tests + lint, update `progress.md`, commit `P<phase>.<task>: <summary>`.
Full spec: `MASTER_PROMPT.md` (Sections 3, 7 and 9 are binding).

## Architecture (final)
- **PC = Windows-native, NO ROS.** Backend (Python 3.12, FastAPI, zenoh-python, SQLite) and
  Tauri 2 app run natively on Windows (must also build on Linux). Never install ROS on Windows.
- **Fleet API** (`fleet_api/`) is the only PC <-> AGV boundary: Zenoh key expressions
  `fcs/agv/<id>/...`, MessagePack payloads, versioned Pydantic schemas, generated TS types.
- **Robots:** ROS 2 Jazzy in Docker on the Pi; `rmw_zenoh` peer-to-peer between AGVs,
  namespace `/agv_<id>/`. `agv_agent` bridges ROS <-> fleet API.
- `robot/` is built and tested only in the Docker dev container (or WSL2 Ubuntu 24.04).

## Repository map
```
docs/               specs: architecture, protocols, formats, runbooks
firmware/agv_mega/  Arduino Mega 2560 firmware (PlatformIO)      — native Windows
robot/              ROS 2 workspace (agv_*) + docker/             — dev container only
fleet_api/          shared fleet API schema (Python pkg + TS types) — native Windows
server/fcs_server/  PC backend (FastAPI + zenoh-python)           — native Windows
ui/                 Tauri 2 + React + TS app                      — native Windows
sim/                fake_agv (pure Python), Gazebo worlds, scenarios
deploy/             Windows .msi + service, Linux .deb, Pi setup scripts
.github/workflows/  CI
```

## Build / run / test
Use PowerShell or cross-platform Python/npm scripts for Windows-native parts (no bash-only).
One click for the whole app: `start.bat [fake|docker|gazebo|none] [desktop|browser] [N]` (N = number of simulated AGVs; docker 1-5 share one map) (scripts/start.ps1: simulator,
backend, UI in their own windows; parts already running are reused), `stop.bat` (scripts/stop.ps1) stops all.
One venv at the repo root: `python -m venv .venv`, then
`.\scripts\setup.ps1` (editable installs of fleet_api, fake_agv, server).
In each Python package: `python -m pytest`, `python -m ruff check .`, `python -m mypy` (strict).
- fleet_api: after changing models run `python -m fleet_api.tsgen` (test fails if TS types are stale)
- fake_agv:  `.\.venv\Scripts\python.exe -m fake_agv --count 5 --auto-start` (Zenoh on tcp/127.0.0.1:7447)
- backend:   `.\scripts\backend.ps1` (http://127.0.0.1:8470, docs /api/v1/docs; admin password in
  server/data/initial_admin_password.txt on first start). Config: server/config/fcs_server.example.toml
- ui:        `cd ui; npm run tauri dev` (or `npm run dev` → http://127.0.0.1:1420); `npm run typecheck|lint|test`.
  `npm run e2e` (Playwright: visual baselines in ui/e2e/__screenshots__ + STOP ALL from every screen, mocked backend;
  `-- --update-snapshots` after an intended visual change). Design system: ui/src/design-system (showcase screen in dev),
  white-label: ui/src/branding.ts. Live UI checks: launch.json `fake-agv-10` + `fcs-backend-live` + `ui/e2e/seed_live.py`.
  After backend API changes: `python -m fcs_server.openapi` then `npm run gen:api` (a server test checks it)
- firmware:  `cd firmware/agv_mega; ..\..\.venv\Scripts\pio.exe test -e native` (needs WinLibs g++),
  `pio run -e mega`; keep decisions in lib/ (native-tested), src/ is hardware glue only
- robot:     `.\scripts\robot.ps1 test` (Docker dev container: colcon build + test; `robot.ps1 image` after
  Dockerfile changes). ROS-free robot Python logic on Windows: `.\scripts\test.ps1 -Only robot` (ruff/mypy
  configs in robot/). Headless SLAM + Nav2 goal check: `.\scripts\robot.ps1 sim-nav`; arm64 Pi image:
  `.\scripts\robot.ps1 pi-image`. Agent end to end: `.\scripts\robot.ps1 sim-agent`; one full simulated AGV for
  the Windows backend/UI: `.\scripts\robot.ps1 sim-serve [-Count N] [-Gazebo] [-Battery PCT]` (AGV i on tcp/127.0.0.1:7447+i; the hall has a dock at (5, 15)), then
  `$env:FCS_ZENOH_CONNECT="tcp/127.0.0.1:7448,..."` and `.\scripts\backend.ps1` (REST flow check:
  `scripts/agent_backend_e2e.py`; missions/routes with 2 AGVs: `scripts/mission_backend_e2e.py`; battery + auto-docking: `scripts/battery_backend_e2e.py` with `-Battery 22`; detection rules: `scripts/rules_backend_e2e.py`; calibration wizards + parameter versions: `scripts/tuning_backend_e2e.py` with `-StartPose "11,3,0" -SimArgs "sim_encoder_scale:=1.05 sim_gyro_bias_rad_s:=0.01 sim_lidar_yaw_error_rad:=0.035"`, docs/tuning.md). The dev container mounts the live fleet_api source (no image rebuild after model changes). Agent param `traffic_mode` = peer (default: zone locks / following / passing with the other AGVs via agv_traffic; needs the site roster from `PUT /api/v1/fleet/roster`, or launch `roster:=1,2` in sims) | solo (only AGV; sim_serve uses it for 1 AGV). Quick interface check without ROS: `python scripts/check_ros_interfaces.py
  robot/agv_interfaces`. ROS namespace is `/agv_<2-digit id>` (fleet_api.keys). rmw_zenoh is peer-to-peer with no
  router (agv_bringup/config/rmw_zenoh_peer.json5 via ZENOH_SESSION_CONFIG_URI) - never add a zenohd router.
- test bot (docs/testbot.md): 4-wheel skid-steer bot, Mega + 2 IBT-2, LiDAR optional (`lidar:=true` = mapping by hand; `autonomy:=true body_length_m:= body_width_m:=` = slow self-driving + auto mapping, off by default, attended only, docs/testbot.md section 9): firmware `pio run -e testbot`,
  Pi `robot_type:=testbot` (base driver hardware=testbot/drive_type=skid, agent lidar_fitted=false, one webcam,
  odom_only). Container checks: `.\scripts\robot.ps1 sim-testbot`, `sim-testbot-auto` (two simulations at once need different ROS_DOMAIN_IDs).
- scenarios: `cd sim/scenarios; ..\..\.venv\Scripts\python.exe -m pytest -q tests` (P3.7 traffic scenarios + P4.1 failure injection, real agent cores, no ROS);
  `python -m fcs_scenarios all|faults|soak --hours 8` with PYTHONPATH = robot/agv_agent;robot/agv_route;robot/agv_traffic;sim/scenarios
- all Windows-native checks (same as CI): `.\scripts\setup.ps1` once, then `.\scripts\test.ps1`
- packaging (P4.3, deploy/README.md): `.\deploy\windows\build.ps1` (PyInstaller backend + Tauri -> .msi with the
  `FCSBackend` service; needs `pip install -e server[package]`), `deploy/linux/build_deb.sh` (on Linux), Pi:
  `deploy/pi/setup.sh --agv-id N --image-tar agv-pi.tar [--robot-type testbot] [--dry-run]`. Backup: `fcs-server backup|restore`,
  `deploy/pi/backup.sh|restore.sh`
Keep this section current as parts land.

## Coding rules
- Python: type hints everywhere, ruff + mypy (strict for new modules), pytest.
- TypeScript: strict, eslint, vitest. C++17 + clang-format. Firmware: non-blocking loop, no `delay()`.
- Every module has a README (purpose, run command, parameters).
- Every parameter has a default, units in its name or docs, and validation. No magic numbers in logic.
- Prefer maintained packages (Nav2, slam_toolbox, robot_localization, rplidar_ros, MediaMTX).
- Secrets / site settings in uncommitted config files with committed `.example` versions.
- Unknown hardware facts: interface + mock + `TODO(hardware)` + blocker in `progress.md`. Never invent.
- Never mark a task done unless its tests pass; hardware-only items are `DONE (sim) – needs hardware test`.

## Hard safety rules (never violate)
1. Safety never depends on the PC or the network. The hardware E-stop chain and the Arduino
   watchdog work without the Pi.
2. The Arduino opens the motor contactor on: bumper hit, a sonar range under the stop distance
   while moving, Pi heartbeat lost for 200 ms, or an E-stop input.
3. The base driver sends zero speed to the hub motors if no velocity command arrives for
   300 ms (manual) or 500 ms (autonomous).
4. A soft E-stop latches. It must be released deliberately from the UI by an engineer or admin,
   and the AGV never auto-resumes.
5. Manual control: dead-man timeout 300 ms, top speed 0.3 m/s by default, and only one
   controller per AGV (control lock).
6. Default limits: 0.5 m/s, 0.44 m/s², and steering range from config. No code path may exceed
   the configured limits.
7. An AGV never enters a lock zone it cannot confirm is free.
8. Every state change and command is written to the audit log with the user and time.
9. Don't write code that bypasses these rules for testing; use the simulator instead.
