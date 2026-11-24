# Route graph format (v1)

The route graph is the road network the AGVs drive on: nodes (points) joined by lanes (edges). It is drawn
in Map Studio, validated on the PC, published to the AGVs over the fleet API and **stored on each AGV**
(`/data/route_graph.yaml`) so the AGV can run with the PC off. The same structure exists as YAML (files),
Pydantic (`fleet_api.models.RouteGraph`) and ROS msg (`agv_interfaces/RouteGraph`).

## 1. YAML

```yaml
format: fcs.route_graph
format_version: 1
graph_id: hall_a
version: 7                     # increments on every publish
map_id: hall_a_2026_11_20      # the occupancy map this graph belongs to
checksum: 5b1f...e2            # sha256, see §3 (omitted/ignored when computing it)
nodes:
  - {id: N1,  x: 1.0, y: 2.0,  type: waypoint}
  - {id: S1,  x: 8.0, y: 2.0,  type: station, heading: 1.5708}
  - {id: C1,  x: 1.0, y: 6.0,  type: charger}
  - {id: D1,  x: 1.0, y: 7.0,  type: dock, heading: 3.1416}
lanes:
  - {id: L1, from: N1, to: S1, width_m: 2.0, direction: two_way, passing_allowed: true,  speed_limit: 0.5}
  - {id: L2, from: N1, to: C1, width_m: 1.2, direction: one_way, passing_allowed: false, speed_limit: 0.3,
     lock_zone_id: Z_aisle_1}
```

### Fields

| Field | Type | Rules |
|---|---|---|
| `id` (node, lane) | string | `^[A-Za-z0-9_\-]{1,32}$`, unique within its kind |
| `x`, `y` | float | metres in the map frame |
| `type` | enum | `waypoint` \| `station` \| `charger` \| `dock` |
| `heading` | float, optional | rad, normalised to (−π, π] on load; required for `dock`, optional elsewhere (omitted = any) |
| `from`, `to` | node id | must exist, `from ≠ to` |
| `width_m` | float | 0.6 – 10.0 (the AGV is 0.45 m wide) |
| `direction` | enum | `one_way` (from → to only) \| `two_way` |
| `passing_allowed` | bool | overtaking also needs `width_m ≥ 1.8` (`traffic.overtake_min_width_m`) |
| `speed_limit` | float | m/s, 0.05 – **0.5** (never above the fleet limit; the AGV clamps again) |
| `lock_zone_id` | string, optional | lanes sharing a zone id form one lock zone (intersections, no-passing aisles) |

## 2. Validation (PC on publish, AGV again on load)

1. Schema and ranges above; `format_version` supported.
2. Unique ids; lane endpoints exist; no self-loops; no duplicate lane between the same ordered pair
   (a `two_way` lane counts in both directions).
3. Every `station`, `charger` and `dock` is reachable from every other one (strong connectivity of the
   directed graph restricted to those nodes).
4. Every `dock` node has a `heading` and exactly one incoming lane.
5. Nodes lie on free space in the referenced map (occupancy below the map's `free_thresh`, default 0.196 as
   written by ROS map_saver, so unknown cells do not count as free) — PC-side only, needs the map.
6. Warnings (not errors): lanes longer than 50 m, lanes narrower than 1.0 m, intersections (nodes with
   ≥ 3 lanes) without a `lock_zone_id`.

## 3. Checksum

`checksum = sha256(canonical_json(graph without the "checksum" key))`, lowercase hex, where `canonical_json`
is UTF-8 JSON with keys sorted, separators `(",", ":")`, floats as produced by Python `json.dumps`
(shortest repr), and lists kept in file order. The AGV rejects a graph whose checksum does not match and
reports `ROUTE-CHECKSUM` alarm. Implemented in `fleet_api.checksum`.

## 4. Versioning

- `version` increments on each publish of the same `graph_id`. An AGV refuses to replace a graph with a
  lower version unless the request carries `force: true` (rollback by an engineer).
- An AGV running a mission never swaps graphs mid-lane: a new graph is staged and activated at the next
  node where the AGV holds no zone lock, or when idle.
- The AGV keeps the last 5 versions for rollback.
