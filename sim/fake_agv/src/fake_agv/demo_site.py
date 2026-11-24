"""A demo hall with a loop road, stations and chargers, plus one looping mission per AGV."""

from __future__ import annotations

from fleet_api.formats import (
    LaneDirection,
    MissionProgram,
    MissionRule,
    MissionStep,
    NodeType,
    RouteGraph,
    RouteLane,
    RouteNode,
    RuleType,
    StepType,
)

from .sensors import Room

ROOM = Room(0.0, 0.0, 30.0, 20.0)
LOOP_Y = (4.0, 16.0)
LOOP_X = (4.0, 26.0)
LOOP_SPACING_M = 2.0
STATION_OFFSET_M = 2.0
LANE_WIDTH_M = 2.0
SPUR_WIDTH_M = 1.2
LOOP_SPEED_M_S = 0.5
SPUR_SPEED_M_S = 0.3
CHARGE_BELOW_PCT = 25.0
CHARGE_RESUME_PCT = 80.0
STATION_WAIT_S = 5.0


def demo_graph(stations_per_side: int = 5) -> RouteGraph:
    nodes: list[RouteNode] = []
    lanes: list[RouteLane] = []

    # Rectangular loop of waypoints, counter-clockwise.
    ring: list[tuple[float, float]] = []
    x0, x1 = LOOP_X
    y0, y1 = LOOP_Y
    steps_x = round((x1 - x0) / LOOP_SPACING_M)
    steps_y = round((y1 - y0) / LOOP_SPACING_M)
    ring += [(x0 + i * LOOP_SPACING_M, y0) for i in range(steps_x)]
    ring += [(x1, y0 + i * LOOP_SPACING_M) for i in range(steps_y)]
    ring += [(x1 - i * LOOP_SPACING_M, y1) for i in range(steps_x)]
    ring += [(x0, y1 - i * LOOP_SPACING_M) for i in range(steps_y)]
    ring_ids = [f"W{i:02d}" for i in range(len(ring))]
    for nid, (x, y) in zip(ring_ids, ring, strict=True):
        nodes.append(RouteNode(id=nid, x=x, y=y))
    for i, nid in enumerate(ring_ids):
        nxt = ring_ids[(i + 1) % len(ring_ids)]
        lanes.append(
            RouteLane(
                id=f"R{i:02d}",
                from_node=nid,
                to_node=nxt,
                width_m=LANE_WIDTH_M,
                direction=LaneDirection.TWO_WAY,
                passing_allowed=True,
                speed_limit=LOOP_SPEED_M_S,
            )
        )

    # Stations below the bottom edge and above the top edge, on spurs.
    bottom = [i for i, (_, y) in enumerate(ring) if y == y0][1:]
    top = [i for i, (_, y) in enumerate(ring) if y == y1][1:]
    for side, idxs, dy, prefix in (
        ("bottom", bottom, -STATION_OFFSET_M, "SA"),
        ("top", top, STATION_OFFSET_M, "SB"),
    ):
        del side
        pick = idxs[:: max(1, len(idxs) // stations_per_side)][:stations_per_side]
        for k, ring_idx in enumerate(pick):
            x, y = ring[ring_idx]
            sid = f"{prefix}{k + 1}"
            nodes.append(RouteNode(id=sid, x=x, y=y + dy, type=NodeType.STATION))
            lanes.append(
                RouteLane(
                    id=f"L{sid}",
                    from_node=ring_ids[ring_idx],
                    to_node=sid,
                    width_m=SPUR_WIDTH_M,
                    direction=LaneDirection.TWO_WAY,
                    speed_limit=SPUR_SPEED_M_S,
                    lock_zone_id=f"Z{sid}",
                )
            )

    # Two chargers left of the loop.
    left = [i for i, (x, _) in enumerate(ring) if x == x0 and y0 < ring[i][1] < y1]
    for k, ring_idx in enumerate(left[:2]):
        x, y = ring[ring_idx]
        cid = f"C{k + 1}"
        nodes.append(RouteNode(id=cid, x=x - STATION_OFFSET_M, y=y, type=NodeType.CHARGER))
        lanes.append(
            RouteLane(
                id=f"L{cid}",
                from_node=ring_ids[ring_idx],
                to_node=cid,
                width_m=SPUR_WIDTH_M,
                direction=LaneDirection.TWO_WAY,
                speed_limit=SPUR_SPEED_M_S,
                lock_zone_id=f"Z{cid}",
            )
        )

    return RouteGraph(
        graph_id="demo_hall", version=1, map_id="demo_hall_map", nodes=nodes, lanes=lanes
    ).with_checksum()


def demo_mission(graph: RouteGraph, index: int) -> MissionProgram:
    stations_a = sorted(n.id for n in graph.nodes if n.id.startswith("SA"))
    stations_b = sorted(n.id for n in graph.nodes if n.id.startswith("SB"))
    a = stations_a[index % len(stations_a)]
    b = stations_b[(index + 2) % len(stations_b)]
    return MissionProgram(
        mission_id=f"demo_loop_{index + 1}",
        version=1,
        name=f"Demo loop {a} <-> {b}",
        route_graph_id=graph.graph_id,
        steps=[
            MissionStep(type=StepType.GO_TO, target=a, loaded_after=True),
            MissionStep(type=StepType.WAIT_S, value=STATION_WAIT_S),
            MissionStep(type=StepType.GO_TO, target=b, loaded_after=False),
            MissionStep(type=StepType.WAIT_S, value=STATION_WAIT_S),
            MissionStep(type=StepType.LOOP, value=0),
        ],
        rules=[
            MissionRule(
                type=RuleType.CHARGE_BELOW_PCT, value=CHARGE_BELOW_PCT, resume_above_pct=CHARGE_RESUME_PCT
            )
        ],
    ).with_checksum()


def spawn_poses(graph: RouteGraph, count: int) -> list[tuple[float, float, float]]:
    """Spread AGVs along the bottom edge of the loop (heading +x), wrapping upward if needed."""
    ring = [n for n in graph.nodes if n.id.startswith("W")]
    poses = []
    for i in range(count):
        n = ring[(i * 2) % len(ring)]
        poses.append((n.x, n.y, 0.0))
    return poses
