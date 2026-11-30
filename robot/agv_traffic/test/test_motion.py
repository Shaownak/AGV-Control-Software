import math

from agv_traffic.messages import OvertakePhase
from agv_traffic.motion import SelfState
from conftest import Fleet, make_fleet


def on_lane(aid: int, x: float, y: float = 0.0, v: float = 0.0, lane: str = "XE", **kw: object) -> SelfState:
    return SelfState(aid, pose=(x, y, 0.0), vx=v, lane_id=lane, lane_speed_m_s=0.5, state="RUNNING_MISSION",
                     **kw)  # type: ignore[arg-type]


def make_pair(leader_x: float = 10.5, me_x: float = 8.0) -> Fleet:
    f = make_fleet([1, 2])
    f.agvs[1].update_self(on_lane(1, me_x))
    f.agvs[2].update_self(on_lane(2, leader_x))
    f.run(1.0)
    return f


def test_following_limit_and_detection_distance() -> None:
    f = make_pair()
    t = f.agvs[1]
    lim = t.follow_limit_m_s("XE", 3.0, "", f.now)
    assert lim is not None and math.isclose(lim, math.sqrt(2 * 0.44 * (2.5 - 0.9 - 1.5)), rel_tol=1e-6)
    f.agvs[2].update_self(on_lane(2, 9.4))
    f.run(0.2)
    assert t.follow_limit_m_s("XE", 3.0, "", f.now) == 0.0  # inside the gap: stop
    f.agvs[2].update_self(on_lane(2, 12.0))
    f.run(0.2)
    assert t.follow_limit_m_s("XE", 3.0, "", f.now) is None  # 4 m ahead: beyond the 3 m detect distance
    f.agvs[2].update_self(on_lane(2, 6.0))
    f.run(0.2)
    assert t.follow_limit_m_s("XE", 3.0, "", f.now) is None  # behind us: not a leader


def test_leader_on_next_lane_and_stopped_time() -> None:
    f = make_fleet([1, 2])
    f.agvs[1].update_self(on_lane(1, 3.5, lane="WX", next_lanes=["XE"]))
    f.agvs[2].update_self(on_lane(2, 6.0))
    f.run(1.0)
    lim = f.agvs[1].follow_limit_m_s("WX", 3.5, "XE", f.now)
    assert lim is not None and lim < 0.5  # 2.5 m ahead along our path, on the next lane
    f.run(5.0)
    assert f.agvs[1].leader_stopped_s("WX", f.now) == 0.0  # only a leader in our own lane counts
    g = make_pair()
    g.run(12.0)
    assert g.agvs[1].leader_stopped_s("XE", g.now) >= 11.0 or g.agvs[1].motion.phase is not OvertakePhase.NONE


def test_full_overtake_of_a_stopped_leader() -> None:
    f = make_pair()
    me = f.agvs[1]
    f.run(9.0)
    assert me.motion.phase is OvertakePhase.NONE
    f.run(0.5)  # leader stopped > 10 s
    assert me.motion.phase in (OvertakePhase.REQUESTING, OvertakePhase.NOTIFYING)
    assert me.leader_stopped_s("XE", f.now) == 0.0  # passing, not rerouting
    f.run(1.5)
    assert "pass:XE" in me.locks.holding and "pass:XE" not in me.held()  # corridor lock is internal
    f.run(1.2)
    assert me.motion.phase is OvertakePhase.SHIFTING
    assert me.overtake_offset_m("XE", 0.4, f.now) == 0.4
    assert f.agvs[2].follow_limit_m_s("XE", 5.5, "", f.now) == 0.0  # leader holds its speed (0) while passed
    me.update_self(on_lane(1, 8.5, y=0.35))
    f.run(0.2)
    assert me.motion.phase is OvertakePhase.PASSING
    assert me.follow_limit_m_s("XE", 3.5, "", f.now) is None  # the passed AGV does not slow us
    me.update_self(on_lane(1, 13.5, y=0.4))
    f.run(0.2)
    assert me.motion.phase is OvertakePhase.MERGING and me.overtake_offset_m("XE", 0.4, f.now) is None
    me.update_self(on_lane(1, 15.0, y=0.05))
    f.run(0.2)
    assert me.motion.phase is OvertakePhase.NONE and "pass:XE" not in me.locks.holding
    assert any("MERGING -> DONE" in e for e in me.events)


def test_person_aborts_overtake_and_narrow_lane_never_passes() -> None:
    f = make_pair()
    me = f.agvs[1]
    f.run(13.5)
    assert me.motion.phase is OvertakePhase.SHIFTING
    me.update_self(on_lane(1, 8.5, y=0.3, person_seen_t=f.now))
    f.run(0.1)
    assert me.motion.phase is OvertakePhase.ABORTING and me.overtake_offset_m("XE", 0.4, f.now) is None
    me.update_self(on_lane(1, 8.5, y=0.0))
    f.run(0.2)
    assert me.motion.phase is OvertakePhase.NONE and "pass:XE" not in me.locks.holding
    f.run(5.0)
    assert me.motion.phase is OvertakePhase.NONE  # no immediate retry after an abort

    g = make_fleet([1, 2])
    g.agvs[1].update_self(on_lane(1, 1.0, lane="WX"))
    g.agvs[2].update_self(on_lane(2, 3.0, lane="WX"))
    g.run(15.0)
    assert g.agvs[1].motion.phase is OvertakePhase.NONE  # 1.2 m wide, no passing: queue (and later reroute)
    assert g.agvs[1].leader_stopped_s("WX", g.now) > 13.0


def test_passing_needs_room_beside_the_leader() -> None:
    """Passing at the lane edge must keep overtake_lateral_clearance_m beside the centred leader: 2.0 m is too narrow
    even with a raised minimum width setting (found by the P3.7 overtake scenario)."""
    from agv_traffic.geometry import LaneGeom
    from agv_traffic.motion import Motion
    from agv_traffic.params import TrafficParams
    from agv_traffic.peers import PeerTable

    p = TrafficParams(overtake_min_width_m=1.8)
    m = Motion(p, PeerTable(1, p))
    me = on_lane(1, 0.0)
    narrow = LaneGeom("L", 0, 0, 30, 0, 2.0, False, True, 0.5, None)
    assert m._allowed(me, narrow, 0.0) == "lane too narrow to pass beside the leader"
    wide = LaneGeom("L", 0, 0, 30, 0, 3.6, False, True, 0.5, None)
    assert m._allowed(me, wide, 0.0) == "no leader in the lane"  # width fine; fails later for another reason


def test_peer_straight_on_past_our_lane_end_is_followed_with_the_short_gap() -> None:
    """We turn off at X (next lane XS); a peer just past X on the straight line (lane XE, not ours) is still in front
    of us until we turn (found by the P3.7 queue scenario)."""
    f = make_fleet([1, 2])
    f.agvs[1].update_self(on_lane(1, 3.0, lane="WX", next_lanes=["XS"]))
    f.agvs[2].update_self(on_lane(2, 5.8))
    f.run(1.0)
    ld = f.agvs[1].motion.leader
    assert ld is not None and ld.off_route and math.isclose(ld.gap_m, 5.8 - 3.0 - 0.9)
    lim = f.agvs[1].follow_limit_m_s("WX", 3.0, "XS", f.now)
    assert lim is not None and math.isclose(lim, math.sqrt(2 * 0.44 * (1.9 - 0.7)), rel_tol=1e-6)
