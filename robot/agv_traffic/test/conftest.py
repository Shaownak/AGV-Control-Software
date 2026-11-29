"""A small fleet of PeerTraffic instances on a simulated message bus (delays, drops, partitions)."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from agv_traffic.messages import LockGrant, LockRelease, LockRequest, Outgoing, PeerState
from agv_traffic.motion import SelfState
from agv_traffic.traffic import PeerTraffic
from fleet_api.formats import Roster, RouteGraph


def cross() -> RouteGraph:
    """W(0,0) - X(5,0) - E(15,0) with intersection zone Z on W-X and X-S; S(5,-5). Lane XE is long, 2.0 m wide
    and allows passing."""
    return RouteGraph.model_validate({
        "graph_id": "g", "version": 1, "map_id": "m",
        "nodes": [{"id": "W", "x": 0.0, "y": 0.0}, {"id": "X", "x": 5.0, "y": 0.0}, {"id": "E", "x": 25.0, "y": 0.0},
                  {"id": "S", "x": 5.0, "y": -5.0}],
        "lanes": [{"id": "WX", "from": "W", "to": "X", "width_m": 1.2, "speed_limit": 0.5, "lock_zone_id": "Z"},
                  {"id": "XS", "from": "X", "to": "S", "width_m": 1.2, "speed_limit": 0.5, "lock_zone_id": "Z"},
                  {"id": "XE", "from": "X", "to": "E", "width_m": 2.0, "speed_limit": 0.5,
                   "passing_allowed": True, "direction": "one_way"}]})


@dataclass
class Fleet:
    agvs: dict[int, PeerTraffic]
    now: float = 1000.0
    delay_s: float = 0.0
    drop: float = 0.0
    cut: set[int] = field(default_factory=set)  # AGVs whose messages are not delivered (silent / partitioned)
    rng: random.Random = field(default_factory=lambda: random.Random(1))
    queue: list[tuple[float, int, Outgoing]] = field(default_factory=list)

    def step(self, dt: float = 0.05, wants: dict[int, tuple[str, ...]] | None = None) -> None:
        self.now += dt
        for aid, t in self.agvs.items():
            if wants and aid in wants:
                t.request(wants[aid], self.now)
            t.tick(self.now)
            for msg in t.drain():
                if aid in self.cut or self.rng.random() < self.drop:
                    continue
                self.queue.append((self.now + self.delay_s * self.rng.random(), aid, msg))
        due = [q for q in self.queue if q[0] <= self.now]
        self.queue = [q for q in self.queue if q[0] > self.now]
        for _, sender, msg in sorted(due, key=lambda q: q[0]):
            for aid, t in self.agvs.items():
                if aid == sender or aid in self.cut:
                    continue
                deliver(t, msg, self.now)

    def run(self, seconds: float, **kw: Any) -> None:
        for _ in range(round(seconds / 0.05)):
            self.step(**kw)


def deliver(t: PeerTraffic, msg: Outgoing, now: float) -> None:
    if isinstance(msg, PeerState):
        t.on_peer_state(msg, now)
    elif isinstance(msg, LockRequest):
        t.on_request(msg, now)
    elif isinstance(msg, LockGrant):
        t.on_grant(msg, now)
    elif isinstance(msg, LockRelease):
        t.on_release(msg, now)


def make_fleet(ids: list[int], roster: list[int] | None = None, poses: dict[int, tuple[float, float]] | None = None,
               graph: RouteGraph | None = None) -> Fleet:
    agvs: dict[int, PeerTraffic] = {}
    r = Roster(roster_version=1, agv_ids=roster if roster is not None else ids)
    for i in ids:
        t = PeerTraffic(i)
        t.set_graph(graph or cross())
        t.set_roster(r)
        x, y = (poses or {}).get(i, (-10.0 * i, 10.0))
        t.update_self(SelfState(i, pose=(x, y, 0.0)))
        agvs[i] = t
    return Fleet(agvs)
