"""Two agents exchanging peer messages share a lock zone: one at a time, the other waits at the stop line."""

from pathlib import Path

import pytest
from agv_traffic.messages import LockGrant, LockRelease, LockRequest, Outgoing, PeerState
from fleet_api.formats import Roster, RouteGraph
from fleet_api.models import AgvState, CommandName, ConfigKind, Role
from test_missions import MissionRig

from agv_agent.robot import NavResult


def line() -> RouteGraph:
    """Q(0,4) - A(0,0) - B(4,0) - C(8,0) - D(12,0); zone X on B-C."""
    return RouteGraph.model_validate({
        "graph_id": "line", "version": 1, "map_id": "hall",
        "nodes": [{"id": "Q", "x": 0.0, "y": 4.0, "type": "station"}, {"id": "A", "x": 0.0, "y": 0.0},
                  {"id": "B", "x": 4.0, "y": 0.0}, {"id": "C", "x": 8.0, "y": 0.0},
                  {"id": "D", "x": 12.0, "y": 0.0, "type": "station"}],
        "lanes": [{"id": "QA", "from": "Q", "to": "A", "width_m": 1.2, "speed_limit": 0.5},
                  {"id": "AB", "from": "A", "to": "B", "width_m": 1.2, "speed_limit": 0.5},
                  {"id": "BC", "from": "B", "to": "C", "width_m": 1.2, "speed_limit": 0.5, "lock_zone_id": "X"},
                  {"id": "CD", "from": "C", "to": "D", "width_m": 1.2, "speed_limit": 0.5}]}).with_checksum()


def deliver(rig: MissionRig, msgs: list[Outgoing]) -> None:
    pt = rig.core.peer_traffic
    assert pt is not None
    for m in msgs:
        if isinstance(m, PeerState):
            pt.on_peer_state(m, rig.t)
        elif isinstance(m, LockRequest):
            pt.on_request(m, rig.t)
        elif isinstance(m, LockGrant):
            pt.on_grant(m, rig.t)
        elif isinstance(m, LockRelease):
            pt.on_release(m, rig.t)


def step_slowly(rig: MissionRig) -> None:
    """The fake controller moves 5 cm per tick toward the end of the last path (1 m/s)."""
    v = rig.robot.view
    if v.nav_result is NavResult.ACTIVE and rig.robot.paths:
        gx, gy, gt = rig.robot.paths[-1][-1]
        x, y, _ = v.pose
        d = ((gx - x) ** 2 + (gy - y) ** 2) ** 0.5
        if d <= 0.05:
            v.pose, v.nav_result = (gx, gy, gt), NavResult.SUCCEEDED
        else:
            v.pose = (x + (gx - x) * 0.05 / d, y + (gy - y) * 0.05 / d, gt)
    rig.tick()


def test_two_agents_take_turns_in_a_zone(tmp_path: Path) -> None:
    rigs = {}
    for aid, pose in ((7, (0.0, 0.0, 0.0)), (8, (0.0, 4.0, 0.0))):
        r = MissionRig(tmp_path / str(aid), agv_id=aid, roster=(7, 8))
        r.robot.view.pose = pose
        r.tick()
        r.put(ConfigKind.ROUTE_GRAPH, line().to_doc())
        rigs[aid] = r
    a, b = rigs[7], rigs[8]

    def run(ticks: int) -> list[tuple[bool, bool]]:
        seen = []
        for _ in range(ticks):
            for r in (a, b):
                step_slowly(r)
            out_a, out_b = a.core.traffic_out(), b.core.traffic_out()
            deliver(b, out_a)
            deliver(a, out_b)
            seen.append(("X" in a.core.traffic.held(), "X" in b.core.traffic.held()))
        return seen

    run(20)  # hear each other
    assert a.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="D").ok
    assert b.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="D").ok
    seen = run(600)
    assert not any(ha and hb for ha, hb in seen)  # never both
    assert any(ha for ha, _ in seen) and any(hb for _, hb in seen)  # both got it in turn
    for r in (a, b):
        assert r.core.state is AgvState.IDLE and r.robot.view.pose[:2] == pytest.approx((12.0, 0.0))
    assert a.core.traffic.held() == frozenset() and b.core.traffic.held() == frozenset()


def test_roster_from_the_pc_replaces_the_parameter(tmp_path: Path) -> None:
    r = MissionRig(tmp_path, roster=(7,))
    r.tick()
    assert r.core.roster is not None and r.core.roster.agv_ids == [7]
    r.put(ConfigKind.ROSTER, Roster(roster_version=5, agv_ids=[7, 8, 9], out_of_service=[9]).to_doc())
    assert r.core.roster.active == {7, 8}
    again = MissionRig(tmp_path, roster=(7,))
    assert again.core.roster is not None and again.core.roster.roster_version == 5  # stored on the AGV
