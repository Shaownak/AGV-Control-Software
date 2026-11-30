# Traffic protocol: peers, zone locks, following, overtaking (v1)

Runs **on the AGVs only** (`agv_traffic`, ROS 2 over `rmw_zenoh` peer-to-peer). The PC is not involved
and its absence changes nothing. All numbers below are parameters (§6) with these defaults.

## 1. Peer broadcast

- Each AGV publishes `PeerState` on `/fleet/peers` at **10 Hz** (`peer_rate_hz`).
- Each AGV keeps a peer table keyed by `agv_id`. A peer is **fresh** if its last `PeerState` is younger than
  **1.0 s** (`peer_stale_s`), otherwise **stale**. A peer stale for longer than **30 s**
  (`peer_gone_s`) is **gone**.
- **Roster:** the list of active AGV ids at the site (pushed from the PC as part of site config, stored on
  every AGV with a `roster_version`). AGVs an engineer marks *out of service* are excluded. A `PeerState`
  from an id not in the roster raises `TRAFFIC-UNKNOWN-PEER` and that peer is treated as fresh-blocking
  (it is respected, never ignored).
- On graceful shutdown an AGV publishes a final `PeerState` with `state = OFFLINE` and empty holdings, so
  peers can drop it at once.

## 2. Zone locks (decentralised mutex with leases)

Lock zones are intersections and no-passing aisles (lanes with the same `lock_zone_id` form one zone).

### Request
1. Before reaching the entrance of a zone (at `lock_request_distance_m` = 3.0 m), the AGV requests
   **the whole chain** of consecutive lock zones on its path up to the next node outside any zone, in one
   go (prevents circular waits between adjacent zones).
2. It publishes `ZoneLockRequest` for each zone at **2 Hz** (`lock_renew_hz`), with an increasing
   `request_seq`, and lists them in `PeerState.requested_locks`.

### Acknowledge (every AGV, for every zone)
A peer P **acks** requester A for zone Z (adds `LockAck{A, Z, seq}` to its `PeerState.acks`) iff
- P does not hold Z, and
- P has no own pending request for Z with higher priority than A, and
- A is the highest-priority fresh requester for Z that P knows of.

**Priority:** an AGV standing inside a lock zone first (it has to get out, e.g. after a Pi reboot inside one), then
loaded before empty, then lower `agv_id`. P acks at most one requester per zone at a time.

### Grant (decided by the requester itself)
A holds Z (publishes `ZoneLockGrant`, moves Z to `holding_locks`) only when **all** of these hold:
1. A is **not isolated**: it has at least one fresh peer, unless it is the only active AGV in the roster.
2. **Quorum:** fresh active peers + A > half of the active roster.
3. **Every fresh peer acks** A's current `request_seq` for Z (and for every zone in the chain).
4. **No peer is stale but not yet gone** (a peer that disappeared less than 30 s ago may have taken any
   zone: wait).
5. No **gone** peer's last known state held or requested Z, or had its pose inside Z's area.
6. A has waited at least `lock_settle_s` = 1.0 s since its first request (≥ 2 renewals heard by peers).

If any condition fails, A **does not enter**: it stops at the zone entrance and keeps requesting. This is
safety rule 7. A zone is an **area**: the union of the corridors (lane width) of its lanes. The stop line is the
last point of the path where the AGV footprint stays `lock_stop_distance_m` = 0.5 m clear of that area, and the
release (below) is measured the same way.

Implementation rules on top (agv_traffic):

- **No self-grant while yielding:** an AGV that acks a higher-priority requester for Z never grants Z to itself on acks
  it collected earlier.
- **Only live chains:** a chain is granted only if the route asked for it within 0.2 s (`lock_grant_fresh_s`).
- **No roster:** without a site roster nothing is granted.
- **Occupied by pose:** no grant while a fresh peer's footprint touches the zone, held or not, and an AGV standing in a
  zone it does not hold acks nobody for that zone. An AGV that rebooted inside a zone comes back fresh without its
  lock, but it still occupies the zone (P4.1 `pi-reboot`).
- **No OFFLINE inside a zone:** an AGV standing inside a zone it holds sends no final `OFFLINE` message, so its last
  pose keeps the zone blocked.

### Lease, renewal, release
- The holder renews at 2 Hz. A **fresh** holder that stops renewing for **1.5 s** (`lock_lease_s`) has
  released the zone (crashed node, mission cancelled).
- A **stale** holder keeps its zones in everyone's table (condition 5): an AGV that loses the network
  inside a zone keeps it blocked until it returns or an engineer marks it out of service.
- The holder releases (`ZoneLockRelease`) once its footprint has fully left the zone
  (+ `lock_release_margin_m` = 0.3 m).
- An isolated holder may finish leaving the zone it holds, but will not be granted any new zone.

### Why it is safe
Two requesters for the same zone each need acks from every fresh peer and a majority quorum; any two
majorities share at least one AGV, and that AGV acks only one requester per zone. Partitioned or silent
AGVs block (conditions 1, 2, 4, 5) instead of being ignored.

## 3. Following

If a peer is ahead in the **same lane** (or on the next lane of our path) within **3.0 m**
(`follow_detect_distance_m`), the AGV follows: it limits its speed to the leader's speed and keeps a gap of
`follow_gap_m` (1.5 m) + braking distance `v² / (2·a_max)` (a_max = 0.44 m/s²) between footprints.
Implemented as an extra speed limit fed to the controller — never as an increase.

## 4. Overtaking

**Trigger** (leader ahead in our lane): leader stopped (`|v| < 0.02 m/s`) for > **10 s**
(`overtake_stopped_s`), or leader ≥ **30 %** slower than our lane speed (`overtake_slower_ratio`) for
> **5 s** (`overtake_slow_s`).

The slow trigger applies to a moving leader. A stopped leader uses the 10 s trigger. After an abort or refusal
the AGV waits `overtake_retry_s` (10 s) before trying again.

**Allowed only if:** lane `passing_allowed`, lane `width_m ≥ 3.6` (`overtake_min_width_m`) and wide enough that the passer, shifted to the lane edge
(minus `overtake_side_margin_m` 0.15 m), keeps `overtake_lateral_clearance_m` (0.3 m) between its footprint and
the centred leader's (with the 0.45 m footprint radius: 3.6 m), no oncoming
peer in the lane (two-way lane: no peer whose path uses the lane in the opposite direction within the
passing length), no person detected on the passing side, and the passing corridor lock is granted.

**Phases** (`PeerState.overtake_phase`): 0 `NONE`, 1 `REQUESTING` (corridor lock `pass:<lane_id>`
requested via §2), 2 `NOTIFYING` (leader sees `overtaking_agv_id` = us in our PeerState; it holds its lane
offset and does not speed up), 3 `SHIFTING` (crab sideways to the passing offset via MPPI offset path),
4 `PASSING`, 5 `MERGING` (when the leader is ≥ 1.5 m behind our footprint, `overtake_merge_gap_m`),
6 `DONE` (release corridor lock), 7 `ABORTING`.

**Abort** (→ `ABORTING`, drop back behind the leader, release lock) if an oncoming AGV, a person or an
obstacle appears in the corridor, or the corridor lock is lost.

## 5. No-passing lanes and blockages

In a lane without passing, the AGV queues behind the leader (following, §3). If the leader stays stopped for
> **60 s** (`queue_reroute_s`), the AGV raises `TRAFFIC-BLOCKED` and reroutes over the route graph if an
alternative path exists (reversing out of a one-way lane is never allowed).

## 6. Parameters

| Name | Default | Unit |
|---|---|---|
| `peer_rate_hz` | 10 | Hz |
| `peer_stale_s` | 1.0 | s |
| `peer_gone_s` | 30 | s |
| `lock_renew_hz` | 2 | Hz |
| `lock_lease_s` | 1.5 | s |
| `lock_settle_s` | 1.0 | s |
| `lock_request_distance_m` | 3.0 | m |
| `lock_stop_distance_m` | 0.5 | m |
| `lock_release_margin_m` | 0.3 | m |
| `follow_detect_distance_m` | 3.0 | m |
| `follow_gap_m` | 1.5 | m |
| `overtake_stopped_s` | 10 | s |
| `overtake_slower_ratio` | 0.30 | — |
| `overtake_slow_s` | 5 | s |
| `overtake_min_width_m` | 3.6 | m |
| `overtake_side_margin_m` | 0.15 | m |
| `overtake_lateral_clearance_m` | 0.30 | m |
| `overtake_merge_gap_m` | 1.5 | m |
| `queue_reroute_s` | 60 | s |

## 7. Detection rules (configured from the PC, enforced on the AGV)

Rules add restrictions on top of all safety layers, never relax them. Example site config:

```yaml
detection_rules:
  - {class: person,   zone: ahead, within_m: 3.0, action: slow, speed_m_s: 0.2}
  - {class: forklift, zone: ahead, within_m: 5.0, action: stop}
```
`zone`: `ahead` | `behind` | `left` | `right` | `any`; `action`: `slow` (with `speed_m_s`) | `stop` |
`alarm`. Optional: `min_score` (0.5), `hold_s` (1.0). Format: `fleet_api.formats.DetectionRules` (config kind
`detection_rules`, doc `site`), set in the UI's Settings screen (`PUT /api/v1/fleet/detection-rules`).

On the AGV (`agv_agent/detection_rules.py`):

- **Bearing** of a detection comes from its camera's mounting and horizontal field of view. Zones are ±45° sectors
  around the base axes.
- **Range** is the 20th percentile of the LiDAR returns inside the box's bearing window (fusion). Without LiDAR
  returns there, it falls back to the pinhole model with an assumed object height per class.
- **Effects** last `hold_s` after the last match. Camera data older than 1 s is ignored.
  - `slow` lowers the speed limit of routes, free goals and teleop.
  - `stop` holds the AGV: route following and docking wait, a free goal is cancelled and sent again once clear,
    teleop is zeroed. It continues by itself once the object is gone, and raises `DETECTION-STOP` while active.
  - `alarm` raises `DETECTION-ALARM`.
