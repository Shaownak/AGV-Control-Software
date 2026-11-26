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

## Run it (one click)

Double-click **`start.bat`**. It opens one window each for simulated AGVs, the backend and the desktop app.
Log in as `admin`; the first password is in `server\data\initial_admin_password.txt`.
**`stop.bat`** closes everything.

| Command | Starts |
|---|---|
| `start.bat` | 5 simulated AGVs (fake_agv) + backend + desktop app (the first build of the app takes several minutes) |
| `start.bat browser` | the same, with the UI in the browser (http://127.0.0.1:1420) |
| `start.bat docker` | one AGV running the real robot software (ROS 2, Nav2, agent) in Docker. Needs Docker Desktop. It boots without a map: use Map Studio → Start mapping. |
| `start.bat docker 3` | three AGVs with the real robot software, all on one shared map (1-5 AGVs) |
| `start.bat gazebo` | the same robot software on a physics-simulated AGV in Gazebo Harmonic (Docker; slower to start) |
| `start.bat none` | backend + UI only, for real AGVs on the network |

Options can be combined, e.g. `start.bat docker browser`. On a fresh clone the first run sets up the Python
environment and installs the UI packages automatically. You still need Python 3.12 and Node.js, plus Rust for the
desktop app (`docs/dev_setup_windows.md`).

Start with `CLAUDE.md` (how to build, run and test) and `docs/architecture.md`.
Current status: `progress.md`.
