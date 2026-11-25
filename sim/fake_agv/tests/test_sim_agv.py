import math
from typing import Any

import pytest
from fleet_api.models import (
    AgvState,
    AlarmMsg,
    CommandName,
    CommandRequest,
    ConfigKind,
    ConfigOp,
    ConfigRequest,
    Role,
    TeleopMsg,
)

from fake_agv import demo_site
from fake_agv.sim_agv import FaultKind, SimAgv

DT = 0.02


class Harness:
    def __init__(self) -> None:
        self.t = 1000.0
        self.graph = demo_site.demo_graph()
        self.mission = demo_site.demo_mission(self.graph, 0)
        pose = demo_site.spawn_poses(self.graph, 1)[0]
        self.agv = SimAgv(1, "AGV-01", pose, self.t, room=demo_site.ROOM)
        self.agv.load_local(self.graph, [self.mission])

    def run(self, seconds: float) -> None:
        for _ in range(round(seconds / DT)):
            self.t += DT
            self.agv.step(DT, self.t)

    def cmd(self, command: CommandName, role: Role = Role.OPERATOR, **params: Any) -> Any:
        return self.agv.handle_command(
            CommandRequest(command=command, params=params, user="tester", role=role), self.t
        )

    def boot(self) -> None:
        self.run(3.5)
        assert self.agv.state is AgvState.IDLE


@pytest.fixture
def h() -> Harness:
    return Harness()


def test_boot_sequence(h: Harness) -> None:
    assert h.agv.state is AgvState.BOOTING
    assert not h.cmd(CommandName.PAUSE).ok
    h.run(1.1)
    assert h.agv.state is AgvState.HOMING
    h.run(2.1)
    assert h.agv.state is AgvState.IDLE and h.agv.motion_enabled


def test_soft_estop_latches_and_needs_engineer(h: Harness) -> None:
    h.boot()
    assert h.cmd(CommandName.START_MISSION, mission_id=h.mission.mission_id).ok
    h.run(3)
    assert math.hypot(h.agv.v[0], h.agv.v[1]) > 0.1
    assert h.cmd(CommandName.SOFT_ESTOP).ok
    assert h.agv.state is AgvState.ESTOP and h.agv.v == (0.0, 0.0, 0.0)
    h.run(2)
    assert h.agv.state is AgvState.ESTOP
    assert not h.cmd(CommandName.RESUME).ok
    assert not h.cmd(CommandName.ENABLE_MOTION).ok
    rel = h.cmd(CommandName.RELEASE_ESTOP, role=Role.OPERATOR)
    assert not rel.ok and "engineer" in rel.message
    assert h.cmd(CommandName.RELEASE_ESTOP, role=Role.ENGINEER).ok
    # never auto-resumes: idle with motion disabled
    assert h.agv.state is AgvState.IDLE and not h.agv.motion_enabled
    x = h.agv.x
    h.run(2)
    assert h.agv.x == pytest.approx(x)
    assert h.cmd(CommandName.ENABLE_MOTION).ok
    assert h.cmd(CommandName.RESUME).ok
    assert h.agv.state is AgvState.RUNNING_MISSION


def test_speed_never_exceeds_limits(h: Harness) -> None:
    h.boot()
    r = h.cmd(CommandName.SET_SPEED_LIMIT, speed_limit_m_s=5.0)
    assert r.ok and r.data["applied_m_s"] == 0.5
    assert h.cmd(CommandName.START_MISSION, mission_id=h.mission.mission_id).ok
    prev = 0.0
    for _ in range(1500):
        h.run(DT)
        speed = math.hypot(h.agv.v[0], h.agv.v[1])
        assert speed <= 0.5 + 1e-9
        assert (speed - prev) / DT <= 0.44 + 1e-6
        prev = speed
    assert not h.cmd(CommandName.SET_SPEED_LIMIT, speed_limit_m_s=-1).ok


def test_manual_control_lock_and_deadman(h: Harness) -> None:
    h.boot()
    assert h.cmd(CommandName.ACQUIRE_CONTROL, session_id="s1").ok
    assert h.agv.state is AgvState.MANUAL
    assert not h.cmd(CommandName.ACQUIRE_CONTROL, session_id="s2").ok  # exclusive
    other = TeleopMsg(session_id="s2", seq=1, vx=0.3, deadman=True)
    assert not h.agv.handle_teleop(other, h.t)
    for i in range(50):  # 1 s of teleop at 50 Hz asking for 1 m/s
        h.agv.handle_teleop(TeleopMsg(session_id="s1", seq=i, vx=1.0, deadman=True), h.t)
        h.run(DT)
    assert math.hypot(h.agv.v[0], h.agv.v[1]) <= 0.3 + 1e-9  # manual top speed
    assert h.agv.v[0] > 0.2
    h.run(0.35 + 0.3 / 0.44)  # stop sending: dead-man then decelerate
    assert h.agv.v[0] == pytest.approx(0.0, abs=1e-6)
    h.agv.handle_teleop(TeleopMsg(session_id="s1", seq=99, vx=0.3, deadman=False), h.t)
    h.run(0.5)
    assert h.agv.v[0] == pytest.approx(0.0, abs=1e-6)
    assert h.cmd(CommandName.RELEASE_CONTROL, session_id="s1").ok
    assert h.agv.state is AgvState.IDLE


def test_mission_progress_and_loop(h: Harness) -> None:
    h.boot()
    assert h.cmd(CommandName.START_MISSION, mission_id=h.mission.mission_id).ok
    seen_steps = set()
    for _ in range(int(400 / 0.5)):
        h.run(0.5)
        if h.agv.run:
            seen_steps.add(h.agv.run.step)
        if h.agv.run and h.agv.run.loops_done >= 1:
            break
    assert {0, 1, 2, 3} <= seen_steps
    assert h.agv.run is not None and h.agv.run.loops_done >= 1


def test_goto_node(h: Harness) -> None:
    h.boot()
    assert h.cmd(CommandName.GOTO_NODE, node_id="C1").ok
    h.run(120)
    c1 = h.graph.node("C1")
    assert c1 is not None
    assert math.hypot(h.agv.x - c1.x, h.agv.y - c1.y) < 0.15
    assert h.agv.state is AgvState.IDLE
    assert not h.cmd(CommandName.GOTO_NODE, node_id="NOPE").ok


def test_hardware_estop_fault_flow(h: Harness) -> None:
    h.boot()
    h.agv.inject_fault(FaultKind.ESTOP_BUTTON)
    out = h.agv.drain_outbox()
    assert any(isinstance(m, AlarmMsg) and m.code == "ESTOP-A" and m.active for m in out)
    assert h.agv.state is AgvState.ESTOP
    assert not h.cmd(CommandName.CLEAR_FAULTS, role=Role.ENGINEER).ok  # still pressed
    h.agv.clear_fault(FaultKind.ESTOP_BUTTON)
    assert h.agv.state is AgvState.ESTOP  # latched
    assert h.cmd(CommandName.CLEAR_FAULTS, role=Role.ENGINEER).ok
    assert h.agv.state is AgvState.IDLE and not h.agv.motion_enabled
    out = h.agv.drain_outbox()
    assert any(isinstance(m, AlarmMsg) and m.code == "ESTOP-A" and not m.active for m in out)


def test_lidar_fault_reports(h: Harness) -> None:
    h.boot()
    h.agv.inject_fault(FaultKind.LIDAR)
    assert h.agv.scan([]) is None
    health = {c.name: c.level.value for c in h.agv.health().checks}
    assert health["lidar"] == "error"
    h.agv.clear_fault(FaultKind.LIDAR)
    assert h.agv.scan([]) is not None


def test_battery_rule_sends_to_charger(h: Harness) -> None:
    h.boot()
    h.agv.inject_fault(FaultKind.BATTERY_LOW)
    assert h.cmd(CommandName.START_MISSION, mission_id=h.mission.mission_id).ok
    charged = False
    for _ in range(int(900 / 0.5)):
        h.run(0.5)
        if h.agv.state is AgvState.CHARGING:
            charged = True
            break
    assert charged
    assert h.agv.current_node.startswith("C")


def test_roles(h: Harness) -> None:
    h.boot()
    assert not h.cmd(CommandName.REBOOT, role=Role.ENGINEER).ok
    assert not h.cmd(CommandName.START_MAPPING).ok
    assert h.cmd(CommandName.START_MAPPING, role=Role.ENGINEER).ok


def test_config_put_versions(h: Harness) -> None:
    h.boot()
    doc = h.graph.model_copy(update={"version": 2}).with_checksum().to_doc()
    put = ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.ROUTE_GRAPH, body=doc, role=Role.ENGINEER)
    assert h.agv.handle_config(put, h.t).ok
    old = h.graph.to_doc()  # version 1
    r = h.agv.handle_config(
        ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.ROUTE_GRAPH, body=old, role=Role.ENGINEER), h.t
    )
    assert not r.ok and "older" in r.message
    r = h.agv.handle_config(
        ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.ROUTE_GRAPH, body=old, force=True, role=Role.ENGINEER),
        h.t,
    )
    assert r.ok
    tampered = dict(doc, version=9)
    r = h.agv.handle_config(
        ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.ROUTE_GRAPH, body=tampered, role=Role.ENGINEER), h.t
    )
    assert not r.ok and "CHECKSUM" in r.message
    r = h.agv.handle_config(
        ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.ROUTE_GRAPH, body=doc, role=Role.OPERATOR), h.t
    )
    assert not r.ok
    lst = h.agv.handle_config(ConfigRequest(op=ConfigOp.LIST, kind=ConfigKind.ROUTE_GRAPH), h.t)
    assert lst.ok and lst.items[0].doc_id == "demo_hall"


def test_status_message_valid(h: Harness) -> None:
    h.boot()
    s = h.agv.status()
    assert s.agv_id == 1 and s.state is AgvState.IDLE and len(s.steering_rad) == 2
    scan = h.agv.scan([(h.agv.x + 1.0, h.agv.y)])
    assert scan is not None and len(scan.ranges_mm) == 180
    assert min(r for r in scan.ranges_mm if r > 0) < 700  # peer 1 m away, radius 0.37


def test_fault_bits_use_arduino_meaning(h: Harness) -> None:
    from fleet_api.faults import decode_fault_bits

    h.boot()
    assert h.agv.status().fault_bits == 0
    h.agv.inject_fault(FaultKind.BUMPER)
    h.agv.inject_fault(FaultKind.LIDAR)  # Pi-side fault: an alarm, but not an Arduino bit
    assert decode_fault_bits(h.agv.status().fault_bits) == ["BUMPER"]
    assert {"BUMPER", "LIDAR-FAIL"} <= set(h.agv.alarms)


def test_lidar_loss_stops_and_recovers(h: Harness) -> None:
    """LIDAR-FAIL stops motion (fault library); it is not latching, so the AGV is IDLE again once scans return."""
    h.boot()
    assert h.cmd(CommandName.START_MISSION, mission_id=h.mission.mission_id).ok
    h.run(3)
    h.agv.inject_fault(FaultKind.LIDAR)
    assert h.agv.state is AgvState.FAULT and h.agv.v == (0.0, 0.0, 0.0)
    h.run(1)
    assert h.agv.v == (0.0, 0.0, 0.0)
    h.agv.clear_fault(FaultKind.LIDAR)
    assert h.agv.state is AgvState.IDLE
    assert "LIDAR-FAIL" not in h.agv.alarms
    assert not h.agv.motion_enabled  # an operator re-enables motion deliberately
