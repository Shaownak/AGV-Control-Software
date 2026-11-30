import math

from agv_route.path import build_path, progress_on
from agv_route.planner import Route, RoutePlanner
from fleet_api.formats import RouteGraph


def test_route_follows_lanes_and_joins_on_lane(plus: RouteGraph) -> None:
    r = RoutePlanner(plus).plan(0.0, 0.0, "E")
    assert isinstance(r, Route)
    assert r.lane_ids == ["L1", "L2"]
    assert math.isclose(r.length_m, 10.0)
    assert [leg.lock_zone_id for leg in r.legs] == ["Z", "Z"]
    assert r.legs[1].speed_limit_m_s == 0.3


def test_one_way_lane_is_never_driven_backwards(plus: RouteGraph) -> None:
    planner = RoutePlanner(plus)
    assert planner.plan(10.0, 5.0, "W") == "no path to W"  # D is a dead end (L6 one way E -> D)
    mid = planner.plan(10.0, 2.5, "D")  # standing in the middle of L6: only forward
    assert isinstance(mid, Route) and mid.lane_ids == ["L6"] and math.isclose(mid.length_m, 2.5)
    assert planner.plan(10.0, 2.5, "E") == "no path to E"


def test_blocked_lane_gives_another_route(plus: RouteGraph) -> None:
    planner = RoutePlanner(plus)
    r = planner.plan(0.0, 0.0, "N", frozenset({"L1"}))
    assert isinstance(r, Route) and r.lane_ids == ["L5", "L7"]
    assert "avoiding L1, L5" in str(planner.plan(0.0, 0.0, "N", frozenset({"L1", "L5"})))


def test_join_segment_and_off_graph(plus: RouteGraph) -> None:
    planner = RoutePlanner(plus)
    r = planner.plan(-0.8, -0.8, "X")
    assert isinstance(r, Route)
    assert r.legs[0].lane_id == "" and r.legs[0].speed_limit_m_s == 0.2
    assert r.lane_ids == ["L1"]
    assert "not on the route graph" in str(planner.plan(20.0, 20.0, "X"))
    assert planner.plan(0.0, 0.0, "nope") == "unknown node nope"
    here = planner.plan(5.0, 5.0, "N")
    assert isinstance(here, Route) and here.legs == ()


def test_path_and_progress(plus: RouteGraph) -> None:
    r = RoutePlanner(plus).plan(0.0, 0.0, "E")
    assert isinstance(r, Route)
    poses = build_path(r.legs, (0.0, 0.0), 0, 1, 0.5, 0.1, None)
    assert math.isclose(poses[-1][0], 9.5) and math.isclose(poses[-1][1], 0.0)
    assert all(math.isclose(p[2], 0.0, abs_tol=1e-9) for p in poses)
    shifted = build_path(r.legs, (0.0, 0.0), 0, 0, 0.0, 0.5, math.pi / 2, {0: 0.3})
    assert all(math.isclose(p[1], 0.3) for p in shifted[1:])
    assert math.isclose(shifted[-1][2], math.pi / 2)
    assert progress_on(r.legs, 2.0, 0.1) == (0, 2.0)
    assert progress_on(r.legs, 7.0, 0.0) == (1, 2.0)
    assert progress_on(r.legs, 2.0, 0.0, from_leg=1)[0] == 1  # never goes back


def test_blocked_lane_under_the_agv_can_be_left_away_from_the_blockage(plus: RouteGraph) -> None:
    """Queued in two-way L1 behind a broken-down AGV toward X: back out to W and go round (P3.7 breakdown scenario)."""
    planner = RoutePlanner(plus)
    assert "not on the route graph" in str(planner.plan(2.0, 0.0, "N", frozenset({"L1"})))  # direction unknown
    r = planner.plan(2.0, 0.0, "N", frozenset({"L1"}), {"L1": "X"})
    assert isinstance(r, Route) and r.lane_ids == ["L1", "L5", "L7"] and r.legs[0].to_node == "W"
    assert math.isclose(r.legs[0].length_m, 2.0)
    fwd = planner.plan(2.0, 0.0, "N", frozenset({"L1"}), {"L1": "W"})  # blockage behind: on toward X
    assert isinstance(fwd, Route) and fwd.legs[0].to_node == "X"
