# Architecture

## 1. Overview

```
                      ┌──────────────────────────── Windows PC (no ROS) ───────────────────────────┐
                      │  Tauri 2 app (React)  ──REST /api/v1 + WS /ws/telemetry──►  fcs_server       │
                      │                                                    (FastAPI, SQLite,       │
                      │                                                     zenoh-python)          │
                      └──────────────────────────────────────────────────────────┬─────────────────┘
                                                                                 │ fleet API
                                                     Zenoh peer mode, MessagePack│ fcs/agv/<id>/...
              ┌───────────────────────────── AGV n (Raspberry Pi 5) ─────────────┴──────────────────┐
              │ Docker: ROS 2 Jazzy, rmw_zenoh (peer)                                               │
              │  agv_agent ◄── ROS topics/services ──► agv_route ─ agv_traffic ─ agv_navigation     │
              │   (fleet API bridge, state machine,          │            ▲                         │
              │    health, config store, log sync)           ▼            │ /agv_<id>/peer (shared) │
              │                                       agv_base_driver ◄── cmd_vel                    │
              │  agv_vision (Hailo YOLO) ── detections        │ RS485         │ USB serial (COBS)    │
              │  MediaMTX (WebRTC, on demand)          2× M0601 hub     Arduino Mega 2560           │
              │                                                          (steppers, sonars, bumpers,│
              │                                                           IMU, INA226, lights,       │
              │                                                           contactor + watchdog)      │
              └──────────────────────────────────────────────────────────────────────────────────────┘
                                   ▲ rmw_zenoh peer-to-peer: PeerState, zone locks ▲
                                   └─────────────── other AGVs ────────────────────┘
```

## 2. Principles

1. **Autonomy lives on the AGV.** Maps, route graph, missions, traffic, docking and safety run on the robot.
   The PC configures and monitors. Killing the PC must not interrupt any mission.
2. **Safety is layered and local** (outermost first):
   1. Hardware E-stop chain in series with the contactor coil (no software involved).
   2. Arduino: contactor MOSFET opened on bumper, sonar stop distance while moving, E-stop input,
      Pi heartbeat lost 200 ms.
   3. Base driver: zero hub speed after 300 ms (manual) / 500 ms (autonomous) without `cmd_vel`;
      hard clamps to configured limits.
   4. Nav2 collision monitor (LiDAR + sonar range layer).
   5. Traffic layer (zone locks, following gap) and detection rules (slow/stop) — only ever *add* restrictions.
3. **One PC ↔ AGV boundary: the fleet API.** ROS never crosses to the PC. `agv_agent` translates between
   ROS topics/services and Zenoh key expressions `fcs/agv/<id>/...` (MessagePack, versioned Pydantic
   schemas in `fleet_api/`). `fake_agv` implements the same API so the backend and UI are developed
   against the simulator on Windows.
4. **No single point of failure.** Zenoh runs in peer mode (no router). AGVs coordinate with each other
   directly over `rmw_zenoh`. The PC is just another peer that may be absent.
5. **Same protocol on wired and Wi-Fi.** The agent reports link type, signal and latency.

## 3. Components

| Component | Runtime | Responsibility |
|---|---|---|
| Arduino Mega firmware | bare metal | steering steppers + homing + limits, sensors, lights, contactor, watchdog |
| `agv_base_driver` | ROS 2 (C++ or Python) | swerve IK/FK, steering-rate limiting, angle wrap / wheel flip, `HubMotorBus`, Arduino link, odometry, cmd timeouts |
| `agv_navigation` | ROS 2 configs | slam_toolbox, AMCL, robot_localization EKF, Nav2 MPPI (Omni), collision monitor, range layer |
| `agv_route` | ROS 2 | route graph store, mission runner (BT), route executor |
| `agv_traffic` | ROS 2 | `PeerState` broadcast 10 Hz, zone-lock leases, following, overtaking, queueing |
| `agv_vision` | ROS 2 + HailoRT | dual camera, YOLO on Hailo-8 (CPU fallback), detections, MediaMTX |
| `agv_agent` | ROS 2 + zenoh | state machine, registration, heartbeat, health, self-test, config store, log sync, fleet API bridge |
| `fleet_api` | Python lib | schemas, key expressions, codec (shared by agent, fake_agv, backend) |
| `fcs_server` | Python 3.12 on Windows | registry, REST, WS fan-out, SQLite, users/JWT, audit, alarms, map/route/mission/param store, log archive |
| `ui` | Tauri 2 | all operator / engineer screens |
| `fake_agv` | Python on Windows | N simulated AGVs on the fleet API, with fault injection |

## 4. AGV state machine (owned by `agv_agent`)

```
BOOTING → HOMING → IDLE ⇄ RUNNING_MISSION
                    ⇅          ⇅
                  MANUAL     PAUSED
IDLE/RUNNING_MISSION → CHARGING → IDLE
any → ESTOP (latched; leaves only via explicit release by engineer/admin → IDLE)
any → FAULT (leaves via fault clear when cause is gone → IDLE)
OFFLINE is assigned by the PC when the AGV's liveliness token disappears; the AGV never reports it.
```

## 5. Data flows and rates

| Flow | Path | Rate |
|---|---|---|
| Status (pose, velocity, state, battery) | AGV → PC `fcs/agv/<id>/status` | 10 Hz |
| Laser scan (downsampled ≤ 360 pts) | AGV → PC | 5 Hz, only while subscribed |
| Peer state | AGV ↔ AGV `/fleet/peers` (rmw_zenoh) | 10 Hz |
| Zone locks | AGV ↔ AGV | 2 Hz renew, 1.5 s lease |
| Teleop | PC → AGV `fcs/agv/<id>/teleop` | 20 Hz, 300 ms dead-man on AGV |
| UI telemetry | backend → UI `/ws/telemetry` | 10 Hz |
| Arduino status | Mega → Pi | 50 Hz |
| Video | MediaMTX (AGV) → UI, WebRTC H.264 | only while viewed |

## 6. Failure behaviour

| Failure | Behaviour |
|---|---|
| PC off / backend crashed | Missions continue. On return, AGVs upload logs; UI catches up. |
| Wi-Fi loss (one AGV) | AGV continues; stale peers ⇒ it waits at the next lock-zone entrance (fail safe). PC marks it OFFLINE. |
| Pi crash / Docker stopped | Mega watchdog opens contactor within 200 ms; lights show fault. |
| Arduino disconnect | Base driver stops hub motors, agent goes FAULT, alarm raised. |
| Stale peer (> 1 s) | Treated as possibly occupying any zone it last held or requested; zones not confirmable are not entered. |

## 7. Deployment

- **PC:** Windows 10/11, `.msi` installs the Tauri app and the backend (PyInstaller) as a Windows service.
  Data in `%ProgramData%\FCS\`. Linux `.deb` + systemd as secondary target.
- **AGV:** Raspberry Pi OS Bookworm 64-bit host; Docker with the arm64 ROS 2 image; devices passed through
  (`/dev/hailo0`, `/dev/agv_mega`, `/dev/agv_rs485`, `/dev/agv_lidar`, `/dev/video*` via udev names).
- **Development:** Windows-native for PC parts and firmware; Docker Desktop dev container for `robot/`.

## 8. Middleware and network

**AGV to AGV (`rmw_zenoh`, peer-to-peer).** Every ROS node on an AGV opens a Zenoh *peer* session with
`agv_bringup/config/rmw_zenoh_peer.json5` (set through `ZENOH_SESSION_CONFIG_URI`, plus `ZENOH_ROUTER_CHECK_ATTEMPTS=-1`):

- no router;
- listen on all interfaces;
- multicast scouting on the LAN.

AGVs discover each other directly, so no machine (PC or AGV) is a single point of failure. Each AGV's topics live
under `/agv_<2-digit id>/`; fleet-wide traffic topics (`/fleet/...`) are shared. Verified between two containers on
one network with no router.

**PC to AGV (fleet API, `zenoh-python`).** The agent holds a liveliness token `fcs/agv/<id>/alive`. The backend
discovers AGVs in one of two ways:

- **multicast scouting** (`zenoh_multicast_scouting = true` in the backend config): the site default, so new AGVs
  appear by themselves;
- **a fixed list** (`zenoh_connect`): when multicast is blocked, or in development, e.g. the Docker AGVs on
  `tcp/127.0.0.1:7448…`.

**Wired / Wi-Fi.** Both links stay up and Linux route metrics prefer the cable (`deploy/pi/network`). Zenoh
listens on all interfaces and reconnects, so a cable pull is a route change, not an outage. The agent reports the
active link, IP and Wi-Fi signal, logs every failover as an event and raises `NETWORK-WEAK` below -75 dBm.

**Simulation.** `robot.ps1 sim-serve -Count N` runs N AGVs (2D simulator) with the same peer config, all localized
on one shared map of the hall (`seed_sim`), each with its fleet API on `127.0.0.1:(7447+i)`.
