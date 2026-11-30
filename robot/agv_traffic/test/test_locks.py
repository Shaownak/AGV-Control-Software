import itertools

from agv_traffic.locks import priority
from agv_traffic.motion import SelfState
from conftest import Fleet, make_fleet
from fleet_api.formats import Roster


def holders(f: Fleet, zone: str = "Z") -> list[int]:
    return [aid for aid, t in f.agvs.items() if zone in t.held()]


def test_contended_zone_goes_to_one_agv_then_the_other() -> None:
    f = make_fleet([1, 2, 3])
    f.run(1.0)  # everyone hears everyone
    want = {1: ("Z",), 2: ("Z",)}
    for _ in range(80):
        f.step(wants=want)
        assert len(holders(f)) <= 1
    assert holders(f) == [1]  # lower id wins (both empty)
    assert "yielding" in f.agvs[2].wait_reason(("Z",)) or "holds it" in f.agvs[2].wait_reason(("Z",))
    f.agvs[1].release("Z", f.now)
    for _ in range(80):
        f.step(wants={2: ("Z",)})
        assert len(holders(f)) <= 1
    assert holders(f) == [2]


def test_loaded_agv_has_priority() -> None:
    assert priority(True, 5) > priority(False, 1) and priority(False, 1) > priority(False, 2)
    f = make_fleet([1, 2])
    f.agvs[2].update_self(SelfState(2, pose=(-20.0, 10.0, 0.0), loaded=True))
    f.run(1.0)
    f.run(4.0, wants={1: ("Z",), 2: ("Z",)})
    assert holders(f) == [2]


def test_mutual_exclusion_under_delays_and_drops() -> None:
    for seed, (delay, drop) in itertools.product(range(6), [(0.15, 0.0), (0.4, 0.1), (0.05, 0.3)]):
        f = make_fleet([1, 2, 3])
        f.rng.seed(seed)
        f.delay_s, f.drop = delay, drop
        f.run(1.5)
        granted_once: set[int] = set()
        for k in range(600):
            wants = {aid: ("Z", "Y") for aid in f.agvs if aid not in granted_once}
            f.step(wants=wants)
            for zone in ("Z", "Y"):
                assert len(holders(f, zone)) <= 1, (seed, delay, drop, k)
            for aid in holders(f):
                if k % 40 == 39:  # hold a while, then leave
                    granted_once.add(aid)
                    f.agvs[aid].release("Z", f.now)
                    f.agvs[aid].release("Y", f.now)
        assert granted_once, (seed, delay, drop)


def test_no_roster_quorum_and_isolation() -> None:
    f = make_fleet([1])
    f.agvs[1].set_roster(None)
    f.run(3.0, wants={1: ("Z",)})
    assert not holders(f) and "no site roster" in f.agvs[1].wait_reason(("Z",))
    solo = make_fleet([1])
    solo.run(1.5, wants={1: ("Z",)})
    assert holders(solo) == [1]  # the only active AGV: no peers needed
    f2 = make_fleet([1, 2], roster=[1, 2, 3, 4])
    f2.run(1.0)
    f2.run(3.0, wants={1: ("Z",)})
    assert not holders(f2) and "no quorum (2 of 4" in f2.agvs[1].wait_reason(("Z",))
    f3 = make_fleet([1], roster=[1, 2])
    f3.run(3.0, wants={1: ("Z",)})
    assert not holders(f3) and "isolated" in f3.agvs[1].wait_reason(("Z",))


def test_silent_peer_blocks_until_gone_and_gone_holder_blocks() -> None:
    f = make_fleet([1, 2, 3])
    f.run(1.0)
    f.cut = {3}  # AGV-03 goes silent
    f.run(3.0, wants={1: ("Z",)})
    assert not holders(f) and "went silent" in f.agvs[1].wait_reason(("Z",))
    f.run(31.0, wants={1: ("Z",)})  # gone after 30 s and it held nothing: quorum 2 of 3 is enough
    assert holders(f) == [1]

    g = make_fleet([1, 2, 3])
    g.run(1.0)
    g.run(3.0, wants={3: ("Z",)})
    assert holders(g) == [3]
    g.cut = {3}  # holder vanishes while holding
    g.run(40.0, wants={1: ("Z",)})
    assert holders(g) == [3] and "AGV-03" in g.agvs[1].wait_reason(("Z",))
    for t in g.agvs.values():  # an engineer marks it out of service
        t.set_roster(Roster(roster_version=2, agv_ids=[1, 2, 3], out_of_service=[3]))
    g.run(2.0, wants={1: ("Z",)})
    assert 1 in holders(g)


def test_unknown_peer_must_agree_and_raises_alarm() -> None:
    f = make_fleet([1, 2, 9], roster=[1, 2])
    f.run(1.0)
    assert "TRAFFIC-UNKNOWN-PEER" in f.agvs[1].alarms
    f.run(3.0, wants={9: ("Z",)})  # 9 is not active in the roster: never granted
    f.run(3.0, wants={1: ("Z",), 9: ("Z",)})
    assert holders(f) == [1]


def test_withdrawn_request_and_offline() -> None:
    f = make_fleet([1, 2], poses={1: (2.0, 0.0), 2: (-20.0, 10.0)})
    f.run(1.0)
    f.run(0.5, wants={2: ("Z",)})
    f.run(2.0)  # route stopped asking: withdrawn, not granted later
    assert not holders(f) and not f.agvs[2].locks.requests
    f.run(3.0, wants={1: ("Z",)})
    assert holders(f) == [1]
    assert f.agvs[1].offline_state(f.now) is None  # standing in Z (pose (2, 0)): never announce OFFLINE
    f.agvs[1].update_self(SelfState(1, pose=(0.0, 20.0, 0.0)))
    assert f.agvs[1].offline_state(f.now) is not None


def test_agv_standing_in_a_zone_it_does_not_hold_blocks_it_and_leaves_first() -> None:
    """AGV-03 came back from a Pi reboot inside Z: fresh, holding nothing, but its pose occupies Z."""
    assert priority(False, 9, inside=True) > priority(True, 1)
    f = make_fleet([1, 2, 3], poses={3: (2.0, 0.0)})
    f.run(1.0)
    f.run(4.0, wants={1: ("Z",)})
    assert not holders(f) and "AGV-03 stands in it" in f.agvs[1].wait_reason(("Z",))
    f.run(4.0, wants={1: ("Z",), 3: ("Z",)})  # both want Z: the one inside gets it (no deadlock), never both
    assert holders(f) == [3]
    f.agvs[3].update_self(SelfState(3, pose=(5.0, -20.0, 0.0)))  # drove out
    f.agvs[3].release("Z", f.now)
    f.run(4.0, wants={1: ("Z",)})
    assert holders(f) == [1]
