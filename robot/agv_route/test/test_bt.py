import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from agv_route.bt import (
    ChargeUntil,
    FollowRoute,
    GoToStation,
    PlanRoute,
    Status,
    WaitForSignal,
    WaitSeconds,
    release_clear_zones,
)
from agv_route.params import RouteParams
from agv_route.traffic import LockedTraffic, SoloTraffic
from conftest import make_world
from fleet_api.formats import RouteGraph

# Stop line before zone Z when coming down lane L5 to W: the footprint (0.45 m) stays 0.5 m clear of the corridor of
# lane L1 (half width 0.6 m), i.e. 1.55 m from L1's centreline (searched in 5 cm steps).
STOP_Y_M = 0.6 + 0.45 + 0.5


def at_stop_line(y: float) -> bool:
    return STOP_Y_M - 0.02 <= y <= STOP_Y_M + 0.07


@dataclass
class ScriptedTraffic:
    """Grants zones from `grant_at` on; scripted following / blockage / passing answers."""

    grant_at: float = math.inf
    holding: set[str] = field(default_factory=set)
    follow: float | None = None
    stopped_s: float = 0.0
    offset: float | None = None
    requests: list[tuple[str, ...]] = field(default_factory=list)

    def request(self, zones: Sequence[str], now: float) -> bool:
        self.requests.append(tuple(zones))
        if now >= self.grant_at:
            self.holding.update(zones)
            return True
        return False

    def release(self, zone: str, now: float) -> None:
        self.holding.discard(zone)

    def held(self) -> frozenset[str]:
        return frozenset(self.holding)

    def wait_reason(self, zones: Sequence[str]) -> str:
        return "AGV-02 holds it"

    def follow_limit_m_s(self, lane_id: str, s_m: float, next_lane_id: str, now: float) -> float | None:
        return self.follow

    def leader_stopped_s(self, lane_id: str, now: float) -> float:
        return self.stopped_s

    def overtake_offset_m(self, lane_id: str, max_offset_m: float, now: float) -> float | None:
        return self.offset


def test_go_to_station_drives_lanes_and_handles_the_zone(plus: RouteGraph) -> None:
    traffic = SoloTraffic()
    w = make_world(plus, (0.0, 0.0, 0.0), traffic)
    node = GoToStation("E", loaded_after=True)
    assert w.run(node.tick, 60) is Status.SUCCESS
    assert math.hypot(w.robot.pose[0] - 10, w.robot.pose[1]) < 0.05
    assert traffic.log == [("request", "Z")]  # E is the end of lane L2 (zone Z): still inside the zone
    assert 0.3 in w.robot.speeds and 0.5 in w.robot.speeds  # lane speed limits
    assert w.robot.speeds[-1] <= 0.1  # approach profile before the goal (no run past the node)
    assert w.loaded == [True]
    assert w.robot.headings[-1] is False and math.isclose(w.robot.paths[-1][-1][2], 0.0)  # E has no heading
    dock = GoToStation("D")
    assert w.run(dock.tick, 60) is Status.SUCCESS
    assert w.robot.headings[-1] is True  # docks have a heading: driven to it
    assert traffic.log[-1] == ("release", "Z")  # left the zone on the way to the dock


def test_locked_zone_stops_at_the_stop_line(plus: RouteGraph) -> None:
    w = make_world(plus, (0.0, 3.0, 0.0), LockedTraffic())  # on L5, route -> W (no zone) -> X (zone Z)
    node = GoToStation("E")
    assert w.run(node.tick, 40) is Status.RUNNING
    assert at_stop_line(w.robot.pose[1]) and abs(w.robot.pose[0]) < 0.05
    assert w.robot.speeds[-1] <= 0.06  # slowed down to the stop line
    assert "zone Z" in w.ctx.board.waiting and "agv_traffic" in w.ctx.board.waiting
    assert any(e.startswith("waiting for zone Z") for e in w.events)


def test_zone_granted_later_lets_the_agv_continue(plus: RouteGraph) -> None:
    traffic = ScriptedTraffic(grant_at=1000.0 + 20.0)
    w = make_world(plus, (0.0, 3.0, 0.0), traffic)
    node = GoToStation("E")
    assert w.run(node.tick, 15) is Status.RUNNING
    assert at_stop_line(w.robot.pose[1])
    assert traffic.requests[0] == ("Z",)
    assert w.run(node.tick, 60) is Status.SUCCESS
    assert "zone Z granted" in w.events


def test_zone_requested_only_near_the_entrance(plus: RouteGraph) -> None:
    traffic = ScriptedTraffic(grant_at=0.0)
    w = make_world(plus, (0.0, 3.0, 0.0), traffic, RouteParams(lock_request_distance_m=2.0))
    node = GoToStation("E")
    w.run(node.tick, 1.0)
    assert traffic.requests == []  # 2.5 m from the zone entrance, request distance 2 m
    assert at_stop_line(w.robot.paths[-1][-1][1])  # first path ends at the stop line
    w.run(node.tick, 6.0)
    assert traffic.requests and w.robot.paths[-1][-1][0] > 9.9  # extended through the zone once granted


def test_reroute_after_navigation_failure(plus: RouteGraph) -> None:
    w = make_world(plus, (0.0, 0.0, 0.0))
    w.robot.fail_next = True
    node = GoToStation("N")
    assert w.run(node.tick, 80) is Status.SUCCESS
    assert any("rerouting around lane" in e for e in w.events)
    assert math.hypot(w.robot.pose[0] - 5, w.robot.pose[1] - 5) < 0.05
    assert w.ctx.board.blocked_until  # the failed lane is avoided for a while


def test_gives_up_without_alternative(plus: RouteGraph) -> None:
    w = make_world(plus, (10.0, 0.0, 0.0))
    node = GoToStation("D")
    w.robot.fail_next = True
    assert w.run(node.tick, 10) is Status.FAILURE
    assert "no path to D avoiding L6" in w.ctx.board.failure


def test_follow_peer_lowers_speed_and_overtake_offsets_path(plus: RouteGraph) -> None:
    traffic = ScriptedTraffic(grant_at=0.0, follow=0.1, offset=0.3)
    w = make_world(plus, (5.0, 5.0, 0.0), traffic)  # at N, route over L7 (2.0 m wide, passing allowed)
    node = GoToStation("C")
    w.run(node.tick, 2.0)
    assert w.robot.speeds[-1] == 0.1
    assert all(math.isclose(p[1], 5.0 - 0.3) for p in w.robot.paths[-1][1:])  # + = left of westbound = -y
    traffic.offset, traffic.follow = None, None
    assert w.run(node.tick, 60) is Status.SUCCESS


def test_stopped_leader_blocks_lane(plus: RouteGraph) -> None:
    traffic = ScriptedTraffic(grant_at=0.0, stopped_s=61.0)
    w = make_world(plus, (0.0, 0.0, 0.0), traffic)
    w.ctx.board.route = None
    assert PlanRoute("E").tick(w.ctx) is Status.SUCCESS
    follow = FollowRoute()
    assert w.run(follow.tick, 1.0) is Status.FAILURE
    assert "TRAFFIC-BLOCKED" in w.ctx.alarms and w.ctx.board.failed_lane == "L1"


def test_release_clear_zones_keeps_zones_the_agv_is_in(plus: RouteGraph) -> None:
    traffic = SoloTraffic(holding={"Z"})
    w = make_world(plus, (5.0, 0.3, 0.0), traffic)
    release_clear_zones(w.ctx, frozenset())
    assert traffic.held() == {"Z"}
    w.robot.pose = (0.0, 1.2, 0.0)  # off lane L1 but the footprint is only 0.15 m out of its corridor
    w.sync()
    release_clear_zones(w.ctx, frozenset())
    assert traffic.held() == {"Z"}
    w.robot.pose = (0.0, 4.0, 0.0)
    w.sync()
    release_clear_zones(w.ctx, frozenset())
    assert traffic.held() == frozenset()


def test_waits_signal_and_charge(plus: RouteGraph) -> None:
    w = make_world(plus, (0.0, 5.0, 0.0))
    assert w.run(WaitSeconds(2.0).tick, 5) is Status.SUCCESS
    sig = WaitForSignal("loaded", timeout_s=1.0)
    assert w.run(sig.tick, 2) is Status.RUNNING and "MISSION-SIGNAL-TIMEOUT" in w.ctx.alarms
    w.ctx.signals.add("loaded")
    assert w.run(sig.tick, 1) is Status.SUCCESS and "loaded" not in w.ctx.signals
    w.robot.battery_pct = 50.0
    charge = ChargeUntil(60.0)
    assert w.run(charge.tick, 1) is Status.RUNNING and w.ctx.board.charging
    w.robot.battery_pct = 61.0
    assert w.run(charge.tick, 1) is Status.SUCCESS and not w.ctx.board.charging
    w.robot.pose = (5.0, 5.0, 0.0)
    w.sync()
    assert ChargeUntil(90.0).tick(w.ctx) is Status.SUCCESS  # not at a charger: skipped
    assert any("skipped" in e for e in w.events)
