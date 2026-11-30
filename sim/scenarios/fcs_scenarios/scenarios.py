"""The P3.7 scenarios: graphs, scripts and a result per scenario (checked by tests/ and the CLI).

All lanes are 0.5 m/s unless noted; the footprint radius is 0.45 m (agv_traffic default).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fleet_api.formats import DetectionRules, MissionProgram, RouteGraph
from fleet_api.models import AgvState

from .world import Metrics, Person, World, WorldParams

__all__ = ["Metrics", "Person", "Result", "World", "WorldParams"]

PASSING_WIDTH_M = 3.6  # agv_traffic overtake_min_width_m: two footprints side by side with 0.3 m between
NARROW_WIDTH_M = 1.2


@dataclass
class Result:
    name: str
    elapsed_s: float
    metrics: Metrics
    arrivals: dict[int, float] = field(default_factory=dict)  # AGV id -> world seconds it became IDLE at its goal
    final: dict[int, tuple[float, float]] = field(default_factory=dict)
    states: dict[int, str] = field(default_factory=dict)
    safety_stops: dict[int, int] = field(default_factory=dict)
    events: dict[int, list[str]] = field(default_factory=dict)
    alarms_seen: dict[int, set[str]] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)

    def has_event(self, agv_id: int, text: str) -> bool:
        return any(text in e for e in self.events[agv_id])

    def summary(self) -> str:
        m = self.metrics
        return (f"{self.name}: {self.elapsed_s:.0f} s, arrivals {self.arrivals}, min gap {m.min_gap_m:.2f} m, "
                f"collisions {m.collisions}, zone conflicts {m.zone_conflicts}, safety stops {self.safety_stops}"
                + (f", {self.extra}" if self.extra else ""))


def _node(i: str, x: float, y: float, t: str = "waypoint") -> dict[str, Any]:
    return {"id": i, "x": x, "y": y, "type": t}


def _lane(i: str, a: str, b: str, zone: str | None = None, width: float = NARROW_WIDTH_M, speed: float = 0.5,
          **kw: Any) -> dict[str, Any]:
    d: dict[str, Any] = {"id": i, "from": a, "to": b, "width_m": width, "speed_limit": speed, **kw}
    if zone:
        d["lock_zone_id"] = zone
    return d


def graph(gid: str, nodes: list[dict[str, Any]], lanes: list[dict[str, Any]]) -> RouteGraph:
    return RouteGraph.model_validate({"graph_id": gid, "version": 1, "map_id": "hall", "nodes": nodes,
                                      "lanes": lanes}).with_checksum()


def run_until_idle(w: World, ids: list[int], timeout_s: float, on_tick: Callable[[World], None] | None = None,
                   ) -> dict[int, float]:
    """Run until every AGV in `ids` is IDLE again (goal reached or given up), or timeout."""
    arrivals: dict[int, float] = {}
    steps = round(timeout_s / w.p.dt_s)
    for _ in range(steps):
        w.step()
        if on_tick is not None:
            on_tick(w)
        for aid in ids:
            if aid not in arrivals and w.agvs[aid].core.state is AgvState.IDLE:
                arrivals[aid] = round(w.elapsed_s, 1)
        if len(arrivals) == len(ids):
            break
    return arrivals


def _result(name: str, w: World, arrivals: dict[int, float], alarms: dict[int, set[str]] | None = None,
            **extra: Any) -> Result:
    return Result(name, w.elapsed_s, w.metrics, arrivals,
                  final={a.agv_id: a.xy for a in w.agvs.values()},
                  states={a.agv_id: a.core.state.value for a in w.agvs.values()},
                  safety_stops={a.agv_id: a.safety_stops for a in w.agvs.values()},
                  events={a.agv_id: list(a.events) for a in w.agvs.values()},
                  alarms_seen=alarms or {a.agv_id: set() for a in w.agvs.values()}, extra=extra)


def _alarm_watch(w: World) -> tuple[dict[int, set[str]], Callable[[World], None]]:
    seen: dict[int, set[str]] = {aid: set() for aid in w.agvs}

    def tick(world: World) -> None:
        for aid, a in world.agvs.items():
            seen[aid] |= set(a.core.alarms)
    return seen, tick


# ---------------------------------------------------------------- 1. intersection
def plus_graph() -> RouteGraph:
    """W(0,0) - X(6,0) - E(12,0) and S(6,-6) - X - N(6,6); intersection zone Z on the 2 m around X."""
    return graph("plus", [
        _node("W", 0, 0, "station"), _node("Wi", 4, 0), _node("X", 6, 0), _node("Ei", 8, 0),
        _node("E", 12, 0, "station"),
        _node("S", 6, -6, "station"), _node("Si", 6, -2), _node("Ni", 6, 2), _node("N", 6, 6, "station")], [
        _lane("a", "W", "Wi"), _lane("b", "Wi", "X", "Z"), _lane("c", "X", "Ei", "Z"), _lane("d", "Ei", "E"),
        _lane("e", "S", "Si"), _lane("f", "Si", "X", "Z"), _lane("g", "X", "Ni", "Z"), _lane("h", "Ni", "N")])


def intersection(params: WorldParams | None = None) -> Result:
    """Two AGVs reach the same intersection at the same time from perpendicular lanes."""
    w = World(plus_graph(), params)
    try:
        w.fleet({1: "W", 2: "S"})
        w.goto(1, "E")
        w.goto(2, "N")
        holders: list[tuple[bool, bool]] = []

        def watch(world: World) -> None:
            holders.append(tuple("Z" in world.agvs[i].core.traffic.held() for i in (1, 2)))  # type: ignore[arg-type]
        arrivals = run_until_idle(w, [1, 2], 180.0, watch)
        both = sum(1 for h1, h2 in holders if h1 and h2)
        return _result("intersection", w, arrivals, both_held_ticks=both)
    finally:
        w.close()


# ---------------------------------------------------------------- 2./3. catching a slow AGV
def corridor_graph(passing: bool) -> RouteGraph:
    """A(0,0) - B(4,0) - C(28,0) - D(32,0) - F(36,0); a side station P(32,4) off D. B-C is the long lane: 3.6 m wide
    with passing, or 1.2 m without."""
    width = PASSING_WIDTH_M if passing else NARROW_WIDTH_M
    return graph("corridor", [
        _node("A", 0, 0, "station"), _node("B", 4, 0), _node("C", 28, 0), _node("D", 32, 0),
        _node("F", 36, 0, "station"), _node("P", 32, 4, "station")], [
        _lane("AB", "A", "B"), _lane("BC", "B", "C", width=width, passing_allowed=passing), _lane("CD", "C", "D"),
        _lane("DF", "D", "F"), _lane("DP", "D", "P")])


SLOW_CAP_M_S = 0.15  # the slow AGV (70 % below the lane speed: the slow trigger of agv_traffic)


def catch_up(passing: bool, params: WorldParams | None = None) -> Result:
    """Fast AGV-01 starts 4.5 m behind slow AGV-02 (max 0.15 m/s). AGV-01 turns off to P at D, AGV-02 goes on to F."""
    w = World(corridor_graph(passing), params)
    try:
        w.fleet({1: (0.0, 0.0, 0.0), 2: (4.5, 0.0, 0.0)}, cap_2=SLOW_CAP_M_S)
        w.goto(1, "P")
        w.goto(2, "F")
        order: list[int] = []

        def watch(world: World) -> None:
            a1, a2 = world.agvs[1], world.agvs[2]
            if abs(a1.xy[1]) > 1.0:  # AGV-01 turned off to P
                return
            ahead = 1 if a1.xy[0] > a2.xy[0] else 2
            if not order or order[-1] != ahead:
                order.append(ahead)
        arrivals = run_until_idle(w, [1, 2], 400.0, watch)
        return _result("overtake" if passing else "queue", w, arrivals, lead_order=order)
    finally:
        w.close()


# ---------------------------------------------------------------- 4. breakdown in a lane
def breakdown_graph(passing: bool) -> RouteGraph:
    """A(0,0) - B(4,0) - C(24,0) - D(28,0) and a bypass B - U(4,6) - V(24,6) - C. The main lane B-C allows passing
    (3.6 m) or not (1.2 m)."""
    width = PASSING_WIDTH_M if passing else NARROW_WIDTH_M
    return graph("breakdown", [
        _node("A", 0, 0, "station"), _node("B", 4, 0), _node("C", 24, 0), _node("D", 28, 0, "station"),
        _node("U", 4, 6), _node("V", 24, 6)], [
        _lane("AB", "A", "B"), _lane("BC", "B", "C", width=width, passing_allowed=passing), _lane("CD", "C", "D"),
        _lane("BU", "B", "U"), _lane("UV", "U", "V"), _lane("VC", "V", "C")])


def breakdown(passing: bool, params: WorldParams | None = None) -> Result:
    """AGV-02 breaks down in the middle of B-C (motors dead, still talking); AGV-01 comes up behind it.
    Passing lane: AGV-01 passes the stopped AGV. No passing: AGV-01 queues behind it, raises TRAFFIC-BLOCKED after
    queue_reroute_s and takes the bypass."""
    w = World(breakdown_graph(passing), params)
    try:
        w.fleet({1: "A", 2: (10.0, 0.0, 0.0)})
        w.goto(2, "D")
        w.run(4.0)
        w.agvs[2].broken = True
        w.goto(1, "D")
        seen, watch = _alarm_watch(w)
        arrivals = run_until_idle(w, [1], 400.0, watch)
        return _result("breakdown-pass" if passing else "breakdown-reroute", w, arrivals, seen,
                       broken_at=w.agvs[2].xy, distance_1=round(w.agvs[1].distance_m, 1))
    finally:
        w.close()


# ---------------------------------------------------------------- 5. person stepping in front
def person_rules() -> DetectionRules:
    return DetectionRules.model_validate({"version": 1, "rules": [
        {"name": "person-slow", "class_name": "person", "within_m": 6.0, "action": "slow", "speed_m_s": 0.2},
        {"name": "person-stop", "class_name": "person", "within_m": 2.0, "action": "stop", "hold_s": 1.0}]})


def person(params: WorldParams | None = None, step_in_at_x: float = 8.0, stay_s: float = 15.0) -> Result:
    """AGV-01 drives A -> C at 0.5 m/s; once it passes x = `step_in_at_x` a person steps into the lane 2.5 m ahead of
    the footprint and stays `stay_s`. The detection rules slow, then hold the AGV; it continues once the person left."""
    g = graph("aisle", [_node("A", 0, 0, "station"), _node("B", 10, 0), _node("C", 20, 0, "station")],
              [_lane("AB", "A", "B"), _lane("BC", "B", "C")])
    w = World(g, params, rules=person_rules())
    try:
        w.fleet({1: "A"})
        w.goto(1, "C")
        a = w.agvs[1]
        w.run(120.0, until=lambda world: a.xy[0] >= step_in_at_x)
        p = Person(a.xy[0] + w.p.footprint_radius_m + 2.5, 0.0, appear_s=w.t, leave_s=w.t + stay_s)
        w.people.append(p)
        seen, watch = _alarm_watch(w)
        stopped_at: list[float] = []

        def tick(world: World) -> None:
            watch(world)
            if p.present(world.t) and a.speed == 0.0 and not stopped_at:
                stopped_at.append(a.xy[0])
        arrivals = run_until_idle(w, [1], 200.0, tick)
        return _result("person", w, arrivals, seen, person_x=p.x, stopped_x=stopped_at[0] if stopped_at else None,
                       person_left_s=round(p.leave_s - w.t0, 1))
    finally:
        w.close()


# ---------------------------------------------------------------- 6. soak: 3 AGVs on mission loops
def hall_graph() -> RouteGraph:
    """A hall with a one-way loop (counter-clockwise) and a two-way cross aisle, 4 stations:

        S1(0,10) <--- N1(10,10) <--- S2(20,10)
          |              || aisle (zone M)  ^
          v              ||                 |
        S4(0,0) ----> N0(10,0) ----> S3(20,0)

    Junctions N0 / N1 are intersection zones J0 / J1. The aisle is narrow and two-way, so it is one lock zone (one
    AGV at a time); the loop is one-way, so AGVs only ever follow each other there."""
    one: dict[str, Any] = {"direction": "one_way"}
    return graph("hall", [
        _node("S1", 0, 10, "station"), _node("N1w", 8, 10), _node("N1", 10, 10), _node("N1e", 12, 10),
        _node("S2", 20, 10, "station"), _node("S4", 0, 0, "station"), _node("N0w", 8, 0), _node("N0", 10, 0),
        _node("N0e", 12, 0), _node("S3", 20, 0, "station"), _node("Mn", 10, 8), _node("Ms", 10, 2)], [
        _lane("b1", "S4", "N0w", **one), _lane("b2", "N0w", "N0", "J0", **one), _lane("b3", "N0", "N0e", "J0", **one),
        _lane("b4", "N0e", "S3", **one), _lane("e", "S3", "S2", **one),
        _lane("t4", "S2", "N1e", **one), _lane("t3", "N1e", "N1", "J1", **one), _lane("t2", "N1", "N1w", "J1", **one),
        _lane("t1", "N1w", "S1", **one), _lane("w", "S1", "S4", **one),
        _lane("m3", "N0", "Ms", "J0"), _lane("m2", "Ms", "Mn", "M"), _lane("m1", "Mn", "N1", "J1")])


def shuttle(mid: str, stops: list[str], wait_s: float = 5.0, graph_id: str = "hall") -> MissionProgram:
    steps: list[dict[str, Any]] = []
    for s in stops:
        steps += [{"type": "go_to", "target": s}, {"type": "wait_s", "value": wait_s}]
    steps.append({"type": "loop", "value": 0})
    return MissionProgram.model_validate({"mission_id": mid, "version": 1, "route_graph_id": graph_id,
                                          "steps": steps}).with_checksum()


SOAK_MISSIONS = {
    1: ("loop-1", "S4", ["S2", "S4"]),  # diagonal through the aisle
    2: ("loop-2", "S3", ["S1", "S3"]),  # the other diagonal
    3: ("loop-3", "S2", ["S3", "S4", "S1", "S2"]),  # around the hall
}


@dataclass
class Soak:
    stalled_s: dict[int, float] = field(default_factory=dict)  # longest time an AGV on a mission did not move
    visits: dict[int, int] = field(default_factory=dict)  # stations reached


def soak(hours: float, params: WorldParams | None = None, progress: Callable[[float], None] | None = None,
         stall_limit_s: float = 180.0) -> Result:
    """3 AGVs run endless mission loops from their own storage (no PC). Records collisions, zone conflicts and the
    longest standstill of every AGV (a deadlock shows as a standstill beyond `stall_limit_s`)."""
    w = World(hall_graph(), params)
    try:
        w.fleet({aid: start for aid, (_, start, _) in SOAK_MISSIONS.items()})
        for aid, (mid, _, stops) in SOAK_MISSIONS.items():
            w.start_mission(aid, shuttle(mid, stops))
        info = Soak({aid: 0.0 for aid in w.agvs}, {aid: 0 for aid in w.agvs})
        still_since = {aid: w.t for aid in w.agvs}
        last_xy = {aid: a.xy for aid, a in w.agvs.items()}
        at_station: dict[int, str] = {}
        stations = [n for n in w.graph.nodes if n.type.value == "station"]
        steps = round(hours * 3600 / w.p.dt_s)
        report_every = round(600 / w.p.dt_s)
        deadlock = False
        for k in range(steps):
            w.step()
            for aid, a in w.agvs.items():
                if math.hypot(a.xy[0] - last_xy[aid][0], a.xy[1] - last_xy[aid][1]) > 0.05:
                    last_xy[aid], still_since[aid] = a.xy, w.t
                waiting_on_purpose = a.core.status().mission.state.value in ("waiting",) and any(
                    math.hypot(n.x - a.xy[0], n.y - a.xy[1]) < 0.1 for n in stations)
                if waiting_on_purpose:
                    still_since[aid] = w.t
                info.stalled_s[aid] = max(info.stalled_s[aid], w.t - still_since[aid])
                near = next((n.id for n in stations if math.hypot(n.x - a.xy[0], n.y - a.xy[1]) < 0.1), "")
                if near and at_station.get(aid) != near:
                    info.visits[aid] += 1
                at_station[aid] = near
            if max(info.stalled_s.values()) > stall_limit_s:
                deadlock = True
                break
            if progress is not None and k % report_every == 0:
                progress(w.elapsed_s)
        return _result("soak", w, {}, deadlock=deadlock, stalled_s={k: round(v) for k, v in info.stalled_s.items()},
                       visits=info.visits, states={a.agv_id: a.core.state.value for a in w.agvs.values()})
    finally:
        w.close()
