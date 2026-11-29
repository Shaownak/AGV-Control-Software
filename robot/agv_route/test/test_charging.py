"""Chargers and docks (P3.4): reservation, staging + docking, charging, undocking, battery policy."""

import math

import pytest
from agv_route.battery import BatteryParams, wants_auto_charge
from agv_route.bt import ChargeAt, GoToStation, Status
from agv_route.traffic import LockedTraffic, SoloTraffic
from conftest import make_world
from fleet_api.formats import LaneDirection, RouteGraph
from test_bt import ScriptedTraffic


@pytest.fixture
def plus(plus: RouteGraph) -> RouteGraph:
    """The plus hall with a valid dock: two-way dock lane L6 (E -> D) and the dock heading along it."""
    nodes = [n.model_copy(update={"heading": math.pi / 2}) if n.id == "D" else n for n in plus.nodes]
    lanes = [ln.model_copy(update={"direction": LaneDirection.TWO_WAY}) if ln.id == "L6" else ln for ln in plus.lanes]
    return plus.model_copy(update={"nodes": nodes, "lanes": lanes})


def test_dock_with_staging_docking_and_charging(plus: RouteGraph) -> None:
    traffic = SoloTraffic()
    w = make_world(plus, (10.0, 0.0, 0.0), traffic)  # at E; dock D(10, 5) is entered over lane L6 from E
    w.robot.battery_pct = 40.0
    node = ChargeAt("D", 60.0)
    assert w.run(node.tick, 60) is Status.RUNNING  # 5 m dock lane at the dock speed (0.15 m/s)
    assert ("request", "dock:D") in traffic.log
    staging = w.robot.paths[-1][-1]
    assert math.isclose(staging[0], 10.0, abs_tol=1e-6) and math.isclose(staging[1], 5.0 - 0.7, abs_tol=0.06)
    assert w.robot.docks == [(10.0, 5.0, math.pi / 2)]  # docking server goal = the dock node with its heading
    assert w.ctx.docked == "D" and w.ctx.board.charging
    w.robot.charging, w.robot.battery_pct = True, 61.0
    assert w.run(node.tick, 1) is Status.SUCCESS
    # Next drive: undock first, then the claim is given free.
    go = GoToStation("E")
    assert w.run(go.tick, 60) is Status.SUCCESS
    assert w.robot.undocks == 1 and w.ctx.docked == "" and ("release", "dock:D") in traffic.log


def test_charge_until_pct_goes_to_the_nearest_free_charger(plus: RouteGraph) -> None:
    traffic = ScriptedTraffic(grant_at=0.0)
    w = make_world(plus, (0.0, 0.0, 0.0), traffic)  # at W: C(0, 5) is nearest, D(10, 5) further
    w.robot.battery_pct = 20.0
    node = ChargeAt("", 30.0)
    w.run(node.tick, 20)
    assert w.ctx.board.claim == "C" and w.ctx.docked == "C"  # a charger node: standing on it counts as docked
    assert math.hypot(w.robot.pose[0], w.robot.pose[1] - 5.0) < 0.05 and w.robot.docks == []


def test_busy_charger_tries_the_next_one(plus: RouteGraph) -> None:
    class BusyC(ScriptedTraffic):
        def request(self, zones, now):  # type: ignore[no-untyped-def]
            return False if "dock:C" in zones else super().request(zones, now)

    w = make_world(plus, (0.0, 0.0, 0.0), BusyC(grant_at=0.0))
    w.robot.battery_pct = 20.0
    node = ChargeAt("", 30.0)
    w.run(node.tick, 4)
    assert w.ctx.board.claim == "" and "charger C" in w.ctx.board.waiting
    w.run(node.tick, 60)
    assert w.ctx.board.claim == "D" and w.ctx.docked == "D"


def test_no_free_charger_waits_and_dock_failure_raises(plus: RouteGraph) -> None:
    w = make_world(plus, (10.0, 0.0, 0.0), LockedTraffic())
    assert w.run(ChargeAt("D", 60.0).tick, 5) is Status.RUNNING and w.ctx.docked == ""
    w2 = make_world(plus, (10.0, 0.0, 0.0), SoloTraffic())
    w2.robot.dock_fail = True
    assert w2.run(ChargeAt("D", 60.0).tick, 60) is Status.FAILURE
    assert w2.ctx.board.failure_alarm == "DOCK-FAILED" and "not detected" in w2.ctx.board.failure


def test_not_charging_raises_charge_failed(plus: RouteGraph) -> None:
    w = make_world(plus, (0.0, 5.0, 0.0))  # on charger C
    w.robot.battery_pct = 20.0
    node = ChargeAt("C", 80.0)
    w.run(node.tick, 25)
    assert "CHARGE-FAILED" not in w.ctx.alarms
    w.run(node.tick, 10)  # 30 s at the charger without charging current
    assert "CHARGE-FAILED" in w.ctx.alarms and w.ctx.docked == "C"


def test_battery_policy() -> None:
    p = BatteryParams()
    base = {"now": 1000.0, "idle": True, "motion_enabled": True, "battery_pct": 20.0, "quiet_since": 900.0,
            "docked_charging": False, "has_charger": True}
    assert wants_auto_charge(p, **base)  # type: ignore[arg-type]
    for key, value in (("idle", False), ("motion_enabled", False), ("battery_pct", 30.0), ("battery_pct", 0.0),
                       ("quiet_since", 990.0), ("docked_charging", True), ("has_charger", False)):
        assert not wants_auto_charge(p, **{**base, key: value}), key  # type: ignore[arg-type]
    assert not wants_auto_charge(BatteryParams(auto_charge=False), **base)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        BatteryParams(auto_charge_below_pct=90.0, auto_charge_resume_pct=80.0)
