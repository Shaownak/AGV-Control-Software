# agv_traffic

Traffic coordination between AGVs: the peer broadcast, decentralised zone locks with leases, following,
overtaking, and queueing / blockage detection (spec: [docs/traffic_protocol.md](../../docs/traffic_protocol.md)).
It is pure Python with no rclpy. `agv_agent` runs it in-process and carries its messages over ROS between AGVs
(`/fleet/peers`, `/fleet/locks/{request,grant,release}`, rmw_zenoh peer-to-peer). The PC is not involved.

| Module | Purpose |
|---|---|
| `messages.py` | ROS-free mirrors of `PeerState`, `LockAck`, `ZoneLockRequest/Grant/Release`; `OvertakePhase` |
| `peers.py` | `PeerTable`: last state per peer, fresh / stale / gone by local receive time, holdings with lease, live requests |
| `locks.py` | `LockManager`: requests whole chains, renews at 2 Hz with increasing `request_seq`, acks one requester per zone, and grants itself only under rules 1–7 (see the module docstring) |
| `motion.py` | `Motion`: leader detection (same lane or next lane, within 3 m), following limit `√(2·a·(gap − follow_gap))`, leader-stopped time, the overtake state machine (`pass:<lane>` corridor lock), and holding speed while being overtaken |
| `geometry.py` | Lane frames (position along / lateral), zone areas from the route graph |
| `traffic.py` | `PeerTraffic`: agv_route's `TrafficPort` on top of all of the above; per-cycle `update_self` → route tick → `tick` → `drain` |
| `params.py` | `TrafficParams` (defaults from the spec §6, plus a few implementation values with units) |

## Safety (rule 7: never enter a zone it cannot confirm is free)

A zone is granted only when all of these hold:

- the AGV is active in the site roster;
- it has quorum and every fresh peer has acknowledged the request;
- no peer is stale and not yet gone;
- no gone peer was last in or near the zone;
- the request has settled for 1 s.

On top of the spec, two implementation rules close race windows:

- An AGV that acknowledges a higher-priority requester never grants the zone to itself on acks it collected earlier.
- A chain is granted only if the route asked for it within the last 0.2 s.

Other guarantees:

- Without a roster nothing is granted.
- The final `OFFLINE` message is not sent while the AGV stands inside a zone it holds. Its last pose keeps the zone blocked for the others until an engineer marks it out of service.

The randomized test (`test_locks.py`, 18 runs with delays up to 0.4 s and up to 30 % message loss) checks that two AGVs never hold a zone at the same time.

## Roster

The site roster is a list of AGV ids, some of them marked out of service. Where it comes from:

- **From the PC:** `PUT /api/v1/fleet/roster` publishes it as config kind `roster`, doc id `site` (`fleet_api.formats.Roster`). Each AGV stores it and keeps it with the PC off.
- **Fallback:** until then, the agent parameter `roster` (launch `roster:=1,2,3`; `sim_serve.sh` passes 1..N).

A peer that is not in the roster raises `TRAFFIC-UNKNOWN-PEER`. It must still agree to every grant, but it does not count towards the quorum.

## Overtaking

The phases are `REQUESTING` → `NOTIFYING` → `SHIFTING` → `PASSING` → `MERGING` → `DONE`, with `ABORTING` as the way out.

**Triggers:**

- the leader in our lane has stood still for 10 s, or
- the moving leader has been at least 30 % slower than the lane speed for 5 s.

**Allowed only if:**

- the lane allows passing and is at least 3.6 m wide, so the passer at the lane edge keeps 0.3 m beside the leader;
- no oncoming peer is in the lane;
- no person was seen by a camera within 1.5 s;
- the lane is long enough to pass and merge.

While passing, agv_route shifts the path by the offset that `overtake_offset_m` returns (left side). After an abort or refusal it waits `overtake_retry_s` (10 s).

TODO(hardware): which side a person is on needs camera calibration. Until then any person blocks passing.

## Test

```powershell
.\scripts\test.ps1 -Only robot
```

This runs the lock protocol (contention, priority, randomized mutual exclusion, quorum, isolation, silent and gone peers, out of service, unknown peers, withdrawal, OFFLINE), following, leader on the next lane, a full overtake, an abort on a person, and narrow lanes.

`agv_agent/test/test_traffic_agents.py` runs two full agents taking turns in a zone.
