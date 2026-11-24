"""Run 5 fake AGVs over real Zenoh on loopback and talk to them like the backend will."""

import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
import zenoh
from fleet_api import decode, encode, keys
from fleet_api.keys import Topic
from fleet_api.models import AgvState, AgvStatus, CommandName, CommandReply, CommandRequest, Role, StopAllMsg
from fleet_api.session import ZenohSettings, open_session

from fake_agv import demo_site
from fake_agv.fleet import FakeFleet, FleetRates, ScheduledFault, build_fleet
from fake_agv.sim_agv import FaultKind

PORT = 17_448
COUNT = 5


@pytest.fixture
def fleet_and_pc() -> Iterator[tuple[FakeFleet, Any]]:
    graph = demo_site.demo_graph()
    missions = [demo_site.demo_mission(graph, i) for i in range(COUNT)]
    agvs = build_fleet(
        COUNT, graph, missions, demo_site.spawn_poses(graph, COUNT), time.time(), demo_site.ROOM
    )
    fleet = FakeFleet(
        agvs,
        ZenohSettings(listen=[f"tcp/127.0.0.1:{PORT}"], multicast_scouting=False),
        FleetRates(),
        [ScheduledFault(5, FaultKind.COMM_DROP, 4.0, 3.0)],
    )
    fleet.start()
    pc = open_session(ZenohSettings(connect=[f"tcp/127.0.0.1:{PORT}"], multicast_scouting=False))
    yield fleet, pc
    pc.close()
    fleet.stop()


def _cmd(
    pc: Any, agv_id: int, command: CommandName, role: Role = Role.OPERATOR, **params: Any
) -> CommandReply:
    req = CommandRequest(command=command, params=params, user="pytest", role=role)
    for r in pc.get(keys.agv_key(agv_id, Topic.CMD), payload=encode(req), timeout=3.0):
        if r.ok is not None:
            return decode(r.ok.payload.to_bytes(), CommandReply)
    raise AssertionError("no reply")


def test_five_agvs_status_commands_and_dropout(fleet_and_pc: tuple[FakeFleet, Any]) -> None:
    _, pc = fleet_and_pc
    latest: dict[int, AgvStatus] = {}
    lock = threading.Lock()

    def on_status(sample: Any) -> None:
        s = decode(sample.payload.to_bytes(), AgvStatus)
        with lock:
            latest[s.agv_id] = s

    alive: dict[int, bool] = {}

    def on_alive(sample: Any) -> None:
        agv_id = keys.parse_agv_key(str(sample.key_expr)).agv_id
        alive[agv_id] = sample.kind == zenoh.SampleKind.PUT

    sub = pc.declare_subscriber(keys.agv_wildcard(Topic.STATUS), on_status)
    lsub = pc.liveliness().declare_subscriber(keys.agv_wildcard(Topic.ALIVE), on_alive, history=True)

    deadline = time.time() + 6.0
    while time.time() < deadline:
        with lock:
            if len(latest) == COUNT and all(s.state is AgvState.IDLE for s in latest.values()):
                break
        time.sleep(0.1)
    with lock:
        assert sorted(latest) == [1, 2, 3, 4, 5]
        assert all(s.state is AgvState.IDLE for s in latest.values())

    assert _cmd(pc, 1, CommandName.PING).ok
    r = _cmd(pc, 2, CommandName.START_MISSION, mission_id="demo_loop_2")
    assert r.ok and r.state is AgvState.RUNNING_MISSION
    assert not _cmd(pc, 2, CommandName.REBOOT).ok  # operator may not reboot

    # AGV 5 drops off the network at t=4 s for 3 s: liveliness goes away, then comes back
    deadline = time.time() + 6.0
    while time.time() < deadline and alive.get(5, True):
        time.sleep(0.1)
    assert alive.get(5) is False
    deadline = time.time() + 6.0
    while time.time() < deadline and not alive.get(5, False):
        time.sleep(0.1)
    assert alive.get(5) is True

    # STOP ALL latches every AGV
    pc.put(keys.STOP_ALL, encode(StopAllMsg(user="pytest")))
    time.sleep(0.6)
    with lock:
        assert all(s.state is AgvState.ESTOP and s.estop_latched for s in latest.values())
    sub.undeclare()
    lsub.undeclare()
