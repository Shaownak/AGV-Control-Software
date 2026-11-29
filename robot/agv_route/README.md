# agv_route

Route following and mission programs on the AGV. Pure Python, no rclpy: `agv_agent` runs it in-process at
20 Hz. It works from the route graph and mission programs stored on the AGV, so it keeps working with the PC off.

| Module | Purpose |
|---|---|
| `planner.py` | `RoutePlanner`: where the AGV joins the graph (on a lane, or within `join_max_dist_m` of a node) and the cheapest lane sequence to a node (Dijkstra). It respects lane direction (never backwards in a one-way lane, also not when starting mid-lane) and skips blocked lanes. |
| `path.py` | Dense paths along lanes for the controller, progress along the route, stop-line cuts, sideways offsets for passing |
| `traffic.py` | `TrafficPort`: the boundary to traffic coordination (zone locks, following, passing, blockages). The agent uses `agv_traffic.PeerTraffic` (`traffic_mode = peer`) or `SoloTraffic` (`traffic_mode = solo`, a site with exactly one AGV). `LockedTraffic` never grants a zone and is used in tests. |
| `bt.py` | Behaviour tree (`Sequence`, `Fallback`) and the route nodes: `FollowRoute`, `GoToStation`, `Dock`, `ChargeUntil`, `AcquireZone`, `ReleaseZone`, `FollowPeer`, `Overtake`, `Reroute`, plus `PlanRoute`, `WaitSeconds`, `WaitForSignal`, `SetLoaded`, `AlignOnMarker` |
| `runner.py` | `MissionRunner`: runs a `MissionProgram` step by step (one tree per step). It also handles `loop`, the `charge_below_pct` rule (charging detour at step boundaries), pause / resume / cancel, and progress (`MissionProgress`). |
| `context.py` | What nodes see each tick: robot actions (`RoutePort`: `follow_path`, `cancel_navigation`, `set_speed_limit`), a robot snapshot, traffic, planner, parameters and the run's blackboard |
| `params.py` | `RouteParams` (defaults, units, validation). Traffic distances follow docs/traffic_protocol.md §6. |

## How a go_to drives

`GoToStation(target)` = `Reroute(Sequence[PlanRoute(target), FollowRoute])`, then optionally `SetLoaded`.
`FollowRoute` does the following on every tick:

1. It tracks progress along the route.
2. It releases zones once the footprint is `lock_release_margin_m` outside all of the zone's lane corridors.
3. Within `lock_request_distance_m` of a lock zone, it requests the whole chain of consecutive zones (`AcquireZone`).
4. It sends Nav2 `follow_path` with the lanes up to the next zone that is not held. That path ends at the stop line: the last point where the AGV footprint (`footprint_radius_m`) stays `lock_stop_distance_m` clear of every lane corridor (lane width) of the chain (**safety rule 7**: a zone is entered only once held).
5. It extends the path when the zone is granted.
6. It sets the lane speed limit, which is only ever lowered: by `FollowPeer`, the dock speed, the AGV limit, or the approach profile `v ≤ √(2·approach_decel_m_s2·d)` before the end of each path (goal or stop line), so the controller does not run past it.
7. It drives to a node heading only at the goal and only if the node has one (`follow_path(..., heading=True)`). Otherwise the AGV keeps its heading and Nav2 uses the position-only `position_goal_checker`. A swerve AGV needs no turn in place, and Nav2's progress checker would count such a turn as no progress.

A navigation failure, or a stopped leader in a no-passing lane for `queue_reroute_s` (which raises `TRAFFIC-BLOCKED`), makes `FollowRoute` fail. `Reroute` then avoids that lane for `reroute_block_s` and plans again, up to `max_reroutes` times.

## Chargers and docks (P3.4)

- `ClaimCharger(target)` reserves a charger or dock through the traffic port (`dock:<node>`). With no target it takes the nearest free one, and moves on to the next one after `charger_claim_timeout_s`.
- `DriveToClaim` drives there:
  - for a dock: `Dock` = `GoToStation` to the staging pose (`dock_staging_m` before the node, at `dock_speed_m_s`), then `DockRobot` (Nav2 docking server, marker);
  - for a charger node: drive to it, and standing there counts as docked.
- `ChargeUntil` charges and raises `CHARGE-FAILED` while no charging current flows.
- `ChargeAt` = claim + drive + charge (`charge_until_pct` steps and `charge_below_pct` detours).
- Every `GoToStation` starts with `Undock`, which runs the docking server's undock for docks and gives the reservation free.
- `battery.py` holds `BatteryParams` and `wants_auto_charge` (the agent's automatic charging, see docs/mission_format.md).

## Agent integration (agv_agent/core.py)

- `start_mission {mission_id}` runs a stored program. The program is checked against the active graph first.
- `goto_node {node_id}` runs a one-step program, so it also follows the lanes and zone locks. `goto_pose` (a click on the map) stays a free Nav2 goal.
- **Pause, soft E-stop, hardware stop or fault:** the run halts (navigation cancelled, mission state `paused`). Only `resume` from an operator continues it (rule 4). The current step starts over: a go_to re-plans from where the AGV stands.
- `cancel_mission` ends the run. Zones the AGV has left are released every tick while no run is active. A zone the AGV is still inside stays held until it leaves.
- **Graph swaps:** a route graph activated during a run is staged and applied once the run is no longer active.
- **Progress and path:** progress goes into `AgvStatus.mission`, and the route path into the `path` topic. While charging, the AGV state is `CHARGING`. Run events are sent as `mission` events and are audited by the PC.

Parameters (agent ROS parameters):

- `traffic_mode`: `peer` (default) or `solo`
- `follow_controller_id`: `FollowPath`
- `follow_goal_checker_id`: `general_goal_checker`
- `follow_position_checker_id`: `position_goal_checker`

End-to-end check with 2 simulated AGVs: `scripts/mission_backend_e2e.py`. It needs `sim-serve -Count 2` and a backend. `RouteParams` defaults are used as they are.

## Not here yet

- **Dock design:** the marker plate and the contacts are TODO(hardware) (progress.md blockers).

## Test

```powershell
.\scripts\test.ps1 -Only robot
```

This runs ruff, mypy (strict) and pytest (planner, path, behaviour tree nodes with a kinematic fake robot, mission runner). In the dev container, `.\scripts\robot.ps1 test` runs colcon build + test.
