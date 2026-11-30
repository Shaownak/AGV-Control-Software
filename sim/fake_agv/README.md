# fake_agv — fleet API simulator (pure Python, no ROS)

**Purpose:** simulates N two-module swerve AGVs that speak the real fleet API (`fleet_api`) over Zenoh, so the
backend and the UI can be developed and tested natively on Windows. Each simulated AGV has the agent state
machine (BOOTING → HOMING → IDLE …), latched soft E-stop (released only by engineer/admin, never
auto-resumes), manual control lock + 300 ms dead-man, clamped speed/accel limits, a mission runner over the
route graph (go_to, wait_s, wait_for_signal, dock, charge_until_pct, loop, charge-below rule), synthetic
LiDAR/sonar, health, alarms, events, logs and configurable faults.

It is **not** the traffic/navigation test bed — zone locks, following and overtaking are tested in ROS 2 +
Gazebo. fake_agv only stops behind another AGV to keep the map readable.

## Run (PowerShell, from the repo root)

```powershell
.\.venv\Scripts\python.exe -m pip install -e "fleet_api[zenoh]" -e "sim/fake_agv[dev]"
.\.venv\Scripts\python.exe -m fake_agv --count 5 --auto-start
.\.venv\Scripts\python.exe -m fake_agv --count 3 --fault 2:estop@20 --fault 3:comm_drop@30+15
```

Default Zenoh endpoint: listens on `tcp/127.0.0.1:7447` (the backend connects there). Add `--scouting` for
multicast discovery, `--listen tcp/0.0.0.0:7447` to expose it on the LAN.

## Parameters

| Option | Default | Meaning |
|---|---|---|
| `--count` | 5 | number of AGVs (1–50), ids 1..N |
| `--listen` / `--connect` | `tcp/127.0.0.1:7447` / — | Zenoh endpoints (repeatable) |
| `--scouting` | off | Zenoh multicast scouting |
| `--graph` | built-in demo hall (30 × 20 m loop, 10 stations, 2 chargers) | route graph YAML |
| `--mission` | one demo loop per AGV | mission YAML (repeatable) |
| `--auto-start` | off | start each AGV's mission once it is IDLE |
| `--fault AGV:KIND@S[+D]` | — | inject at S seconds, clear after D seconds. Kinds: `estop`, `bumper`, `lidar`, `arduino`, `motor`, `battery_low`, `comm_drop` |
| `--duration` | 0 (forever) | stop after N seconds |
| `--status-hz` | 10 | status publish rate |
| `--journal-dir` | a new temporary folder | where each AGV keeps its journal (`agv_<id>/`) for log upload and replay (P4.2) |

Simulator constants (track width, battery drain, room size …) are in `SimParams` (`fake_agv/sim_agv.py`) and
`fake_agv/demo_site.py`; they are simulation values, not hardware facts.

Clearing latched faults works like on the robot: removing the cause (e.g. `+D` on an `estop` fault) is not
enough; an engineer sends `clear_faults`, then `enable_motion`.

## Test

```powershell
cd sim/fake_agv; ..\..\.venv\Scripts\python.exe -m pytest; ..\..\.venv\Scripts\python.exe -m ruff check .; ..\..\.venv\Scripts\python.exe -m mypy
```
