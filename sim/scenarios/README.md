# sim/scenarios — traffic scenarios (P3.7) and failure injection (P4.1)

Scripted multi-AGV scenarios that run the **real AGV software**: `AgentCore` from `agv_agent`, with
`agv_route` (missions, lanes, zone locks, reroute) and `agv_traffic` (peer protocol, following,
overtaking). They run in-process on kinematic swerve AGVs, with no ROS, no Zenoh and **no PC**. AGVs
run goals and missions from their own storage, as on site with the PC process killed. The suite is pure
Python and runs natively on Windows and in CI.

## What the world simulates (`fcs_scenarios/world.py`)
- **Controller.** It follows the last path the agent sent, at the agent's speed limit. Acceleration and
  braking are both 0.44 m/s², and it brakes to a stop at the path end. A per-AGV speed cap gives a
  slow AGV.
- **Breakdown.** The motors are dead and the speed is 0, but the agent keeps running and talking.
- **Protective field.** This is the last line of defence (LiDAR/sonar stop): a rectangle as wide as the
  footprint, reaching 0.5 m ahead of it. Every trip is counted. The traffic layer should keep AGVs out
  of each other's field, so every scenario requires 0 trips.
- **Peer messages.** They are delivered all-to-all every 50 ms tick, with optional random loss.
- **People.** Each is a scripted obstacle. The front camera (60° field of view, 10 m range) turns a
  person into a `DetectionsMsg` plus a LiDAR range, so the AGV's detection rules act on it.
- **Metrics.** The world records the minimum gap between footprints, collision ticks, and ticks with
  two AGVs in one lock zone.
- **Mega.** A Pi heartbeat watchdog: with the agent down or the USB link lost for more than 0.2 s, the contactor
  opens and HEARTBEAT-LOST latches until a fault clear. Motors only move with the contactor closed.
- **PC.** Off by default. When on, it sends a heartbeat with its backend instance id every second.
- **Manual drive.** In MANUAL the AGV moves with the agent's teleop output.

## Scenarios (`fcs_scenarios/scenarios.py`, pass criteria in `checks.py`)
| name | setup | must hold |
|---|---|---|
| intersection | 2 AGVs reach zone Z from perpendicular lanes at the same time | never both in Z; both arrive |
| overtake | fast AGV catches a 0.15 m/s AGV in a 3.6 m passing lane | overtake completes; ≥ 0.25 m beside; fast arrives first |
| queue | same, but a 1.2 m lane without passing | no overtake attempt; order kept; no field trips |
| breakdown-pass | AGV breaks down in a passing lane | the follower passes it after 10 s stopped |
| breakdown-reroute | AGV breaks down in a narrow lane | follower queues, raises TRAFFIC-BLOCKED after 60 s, backs out, takes the bypass |
| person | a person steps into the lane 2.5 m ahead for 15 s | slow rule, then DETECTION-STOP; ≥ 1 m from the person; continues after |
| soak | 3 AGVs on endless mission loops in a hall (one-way loop, two-way aisle zone) | no collision, no zone conflict, no standstill > 180 s, stations keep being reached |

Every scenario also requires 0 collisions and 0 zone conflicts.

## Failure injection (`fcs_scenarios/faults.py`, P4.1)
Injections in the world: `net_down` (Wi-Fi gone: no peer messages or PC), `reboot(aid, down_s)` (everything on the Pi
stops, a new `AgentCore` starts from the same config store later), `hang(aid)` (the agent stops for good: a stale
peer), `usb_connected = False` (Arduino link lost), `set_pc(on, instance)`.

| name | injection | must hold |
|---|---|---|
| wifi-one | AGV-01 loses Wi-Fi for 60 s (hall, 3 AGVs on loops) | it takes no zone while cut off; the others take none while it is stale; all recover |
| wifi-all | all 3 lose Wi-Fi for 60 s | no zone taken while cut off; missions keep running; all recover |
| pc-off-on | PC killed while AGV-04 is driven by hand, back 60 s later as a new instance | AGV-04 stops within 1 s; its control lock ends 10 s after the last heartbeat; the dead session is refused; the new PC drives it; missions never leave RUNNING_MISSION |
| pi-reboot | AGV-03's Pi reboots inside aisle zone M (down 45 s) while AGV-01 wants M | nobody is granted M while AGV-03 stands there; it boots into FAULT at once and does not move until the operator clears, enables and restarts it; then it leaves M first |
| arduino-disconnect | AGV-03's USB link to the Mega drops for 15 s while driving | stops within 0.5 s; FAULT + ARDUINO-LINK; still FAULT and still standing 30 s after the link returns; clear + enable + resume continues the mission |
| stale-peer | parked AGV-03 hangs for good beside an intersection with 2 shuttling AGVs | no grant while it is stale (30 s); grants resume once it is gone |

All of them also require no protective-field trip, and every AGV reaches a station and never stands still for more
than 180 s in the 300 s after recovery. `wifi-one` and `pi-reboot` also run with 20 % peer message loss.

## Run
```powershell
cd sim\scenarios
..\..\.venv\Scripts\python.exe -m pytest -q tests        # all scenarios, faults + a 15 min soak (~1 min)
$env:PYTHONPATH = "..\..\robot\agv_agent;..\..\robot\agv_route;..\..\robot\agv_traffic;."
..\..\.venv\Scripts\python.exe -m fcs_scenarios all              # one line per scenario
..\..\.venv\Scripts\python.exe -m fcs_scenarios all --loss 0.2   # with 20 % peer message loss
..\..\.venv\Scripts\python.exe -m fcs_scenarios faults           # P4.1 failure injection, one line each
..\..\.venv\Scripts\python.exe -m fcs_scenarios soak --hours 8   # Phase 3 acceptance (~4 min)
```
`scripts/test.ps1 -Only robot` runs ruff, mypy (strict) and the tests.

## Parameters (`WorldParams`)
| parameter | default | unit / meaning |
|---|---|---|
| `dt_s` | 0.05 | s, agent cycle |
| `accel_m_s2` | 0.44 | m/s², controller acceleration and braking |
| `footprint_radius_m` | 0.45 | m, same as agv_traffic |
| `safety_stop_m` | 0.5 | m, protective field length ahead of the footprint |
| `safety_side_m` | 0.05 | m, field margin beside the footprint |
| `person_radius_m` | 0.3 | m |
| `camera_range_m` / `camera_hfov_rad` | 10 / 60° | front camera |
| `message_loss` | 0.0 | probability of losing one peer message to one AGV, in [0, 1) |
| `seed` | 1 | random seed for message loss |
| `mega_heartbeat_timeout_s` | 0.2 | s, Arduino watchdog (rule 2) |
| `pc_heartbeat_s` | 1.0 | s, PC heartbeat period while the PC is on |

## Limits
- The kinematics are idealised: no path-tracking error, no localisation noise. The obstacle is modelled
  only in the protective field, not in Nav2's costmap.
- Message latency is one tick at most. A Wi-Fi loss cuts an AGV off completely. One-way partitions (A hears B, B
  does not hear A) are not simulated; the agv_traffic unit tests only cover random delays and drops.
- The PC is modelled only by heartbeats and commands. The backend's own reconnect handling (registry online/offline)
  is tested in server/.
- Gazebo checks with real Nav2 remain in `robot.ps1 sim-serve -Gazebo` (`scripts/mission_backend_e2e.py`).
