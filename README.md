# Fleet Control Station (FCS)

Control software for a fleet of autonomous two-module swerve-drive AGVs.

| Part | Where it runs | Folder |
|---|---|---|
| Arduino Mega firmware (steppers, sonars, bumpers, IMU, battery, lights, contactor, watchdog) | AGV | `firmware/agv_mega/` |
| ROS 2 Jazzy robot stack (base driver, navigation, routes, traffic, vision, agent) | AGV (Docker on Pi 5) | `robot/` |
| Fleet API schema (Zenoh + MessagePack) | shared | `fleet_api/` |
| PC backend (FastAPI + zenoh-python, no ROS) | Windows PC | `server/` |
| Desktop app (Tauri 2 + React) | Windows PC | `ui/` |
| Simulator (`fake_agv`, Gazebo) | Windows PC / Docker | `sim/` |
| Installers and setup scripts | PC / Pi | `deploy/` |

Start with `CLAUDE.md` (how to build, run and test) and `docs/architecture.md`.
Current status: `progress.md`.
