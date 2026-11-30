"""P3.7 scenario tests: real agent cores (agv_route + agv_traffic) on kinematic AGVs, no PC, no ROS."""

import math

import pytest

from fcs_scenarios import scenarios as sc
from fcs_scenarios.checks import CHECKS, check_soak
from fcs_scenarios.world import Person, World, WorldParams


@pytest.mark.parametrize("name", list(CHECKS))
def test_scenario(name: str) -> None:
    run, check = CHECKS[name]
    res = run(None)
    assert check(res) == [], res.summary()


@pytest.mark.parametrize("name", ["intersection", "overtake", "breakdown-reroute"])
def test_scenario_with_message_loss(name: str) -> None:
    """20 % of all peer messages lost: slower, still safe."""
    run, check = CHECKS[name]
    res = run(WorldParams(message_loss=0.2, seed=7))
    assert check(res) == [], res.summary()


def test_soak_three_agvs_without_pc() -> None:
    """Phase 3 acceptance in short (the 8 h run: `python -m fcs_scenarios soak --hours 8`)."""
    res = sc.soak(0.25)
    assert check_soak(res) == [], res.summary()


def test_safety_field_stops_on_an_obstacle_the_traffic_layer_cannot_see() -> None:
    """The world's protective field is the last line of defence and counts every trip (a person straight ahead with
    no detection rules configured)."""
    g = sc.graph("aisle", [sc._node("A", 0, 0, "station"), sc._node("B", 10, 0, "station")], [sc._lane("AB", "A", "B")])
    w = World(g)
    try:
        w.fleet({1: "A"})
        w.people.append(Person(4.0, 0.0, appear_s=w.t))
        w.goto(1, "B")
        w.run(30.0)
        a = w.agvs[1]
        assert a.safety_stops >= 1 and a.xy[0] < 4.0 - 0.45 - 0.3
        assert w.metrics.collisions == 0 and w.metrics.person_min_gap_m >= 0.0
    finally:
        w.close()


def test_world_params_are_validated() -> None:
    with pytest.raises(ValueError):
        WorldParams(message_loss=1.0)
    with pytest.raises(ValueError):
        WorldParams(dt_s=0.0)
    assert math.isclose(WorldParams().footprint_radius_m, 0.45)
