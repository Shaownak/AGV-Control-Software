import math
from pathlib import Path

import pytest
from fleet_api.faults import encode_fault_codes
from fleet_api.formats import RouteGraph
from fleet_api.models import (
    AgvState,
    AlarmMsg,
    AutoMap,
    CommandName,
    CommandRequest,
    ConfigKind,
    ConfigOp,
    ConfigRequest,
    EventMsg,
    Role,
    TeleopMsg,
)

from agv_agent.config_store import ConfigStore
from agv_agent.core import AgentCore, AgentParams
from agv_agent.frontier import Frontier
from agv_agent.robot import HOMED, FakeRobot, NavResult, RobotView
from agv_agent.system_health import SystemSample


def healthy_view() -> RobotView:
    return RobotView(base_age_s=0.05, base_link_ready=True, homing_state=(HOMED, HOMED), scan_age_s=0.1,
                     odom_age_s=0.02, imu_age_s=0.02, nav_ready=True, pose_ok=True, localization_score=0.9,
                     battery_pct=80.0, battery_v=15.8, camera_ok={"front": True, "rear": True},
                     detector_backend={"front": "mock", "rear": "mock"}, vision_age_s=0.5)


class Rig:
    def __init__(self, tmp: Path, view: RobotView | None = None, agv_id: int = 7, **params: object) -> None:
        self.robot = FakeRobot(view=view or healthy_view())
        self.t = 1000.0
        self.core = AgentCore(agv_id, self.robot, ConfigStore(tmp / "config"), self.t,
                              params=AgentParams(**params))  # type: ignore[arg-type]

    def tick(self, seconds: float = 0.05) -> None:
        steps = max(1, round(seconds / 0.05))
        for _ in range(steps):
            self.t += 0.05
            self.core.tick(self.t, self.robot.view)

    def cmd(self, command: CommandName, role: Role = Role.ENGINEER, **params: object):  # type: ignore[no-untyped-def]
        return self.core.handle_command(CommandRequest(command=command, params=params, user="tester", role=role),
                                        self.t)

    def events(self) -> list[str]:
        return [m.message for m in self.core.drain_outbox() if isinstance(m, EventMsg)]


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    r = Rig(tmp_path)
    r.tick()
    assert r.core.state is AgvState.IDLE
    return r


def test_boot_waits_for_base_and_navigation(tmp_path: Path) -> None:
    view = healthy_view()
    view.nav_ready = False
    view.homing_state = (1, 1)
    r = Rig(tmp_path, view)
    r.tick(1.0)
    assert r.core.state is AgvState.BOOTING
    assert not r.cmd(CommandName.ENABLE_MOTION).ok  # commands refused while booting
    r.robot.view.nav_ready = True
    r.tick()
    assert r.core.state is AgvState.HOMING
    r.robot.view.homing_state = (HOMED, HOMED)
    r.tick()
    assert r.core.state is AgvState.IDLE


def test_boot_without_map_does_not_wait_for_nav(tmp_path: Path) -> None:
    view = healthy_view()
    view.nav_ready, view.nav_expected = False, False
    r = Rig(tmp_path, view)
    r.tick()
    assert r.core.state is AgvState.IDLE
    assert not r.cmd(CommandName.GOTO_POSE, x=1.0, y=0.0).ok  # but no goals without navigation
    assert r.cmd(CommandName.START_MAPPING).ok


def test_boot_timeout_faults(tmp_path: Path) -> None:
    view = healthy_view()
    view.base_age_s = math.inf
    r = Rig(tmp_path, view, boot_timeout_s=5.0)
    r.tick(6.0)
    assert r.core.state is AgvState.FAULT
    assert "boot timeout" in r.events()[-1]


def test_soft_estop_latches_and_never_auto_resumes(rig: Rig) -> None:
    assert rig.cmd(CommandName.ENABLE_MOTION).ok and rig.robot.view.contactor_closed
    assert rig.cmd(CommandName.GOTO_POSE, x=2.0, y=1.0).ok
    assert rig.core.state is AgvState.RUNNING_MISSION
    assert rig.cmd(CommandName.SOFT_ESTOP, role=Role.OPERATOR).ok
    assert rig.core.state is AgvState.ESTOP and rig.core.estop_latched
    assert rig.robot.called("cancel_navigation") == 1
    assert not rig.robot.view.contactor_closed
    rig.tick(5.0)
    assert rig.core.state is AgvState.ESTOP  # stays latched
    assert not rig.cmd(CommandName.ENABLE_MOTION).ok
    assert not rig.cmd(CommandName.RELEASE_ESTOP, role=Role.OPERATOR).ok  # engineer only
    assert rig.cmd(CommandName.RELEASE_ESTOP).ok
    rig.tick()
    assert rig.core.state is AgvState.IDLE and not rig.robot.view.contactor_closed  # motion stays off
    assert "ESTOP-SOFT" not in rig.core.alarms


def test_soft_estop_accepted_while_booting(tmp_path: Path) -> None:
    view = healthy_view()
    view.nav_ready = False
    r = Rig(tmp_path, view)
    r.tick()
    assert r.cmd(CommandName.SOFT_ESTOP, role=Role.OPERATOR).ok
    assert r.core.estop_latched


def test_stop_all_latches_soft_estop(rig: Rig) -> None:
    rig.core.stop_all("op", rig.t)
    assert rig.core.state is AgvState.ESTOP and rig.core.estop_latched


def test_hardware_estop_and_bumper(rig: Rig) -> None:
    rig.cmd(CommandName.ENABLE_MOTION)
    rig.robot.view.estop_inputs = 1
    rig.robot.view.fault_bits = encode_fault_codes(["ESTOP-A"])
    rig.robot.view.contactor_closed = False
    rig.tick()
    assert rig.core.state is AgvState.ESTOP and "ESTOP-A" in rig.core.alarms
    assert not rig.cmd(CommandName.CLEAR_FAULTS).ok  # still pressed
    rig.robot.view.estop_inputs = 0
    rig.tick()
    assert rig.core.state is AgvState.ESTOP  # Mega latches until FAULT_CLEAR
    assert rig.cmd(CommandName.CLEAR_FAULTS).ok
    rig.tick()
    assert rig.core.state is AgvState.IDLE and not rig.robot.view.contactor_closed
    # bumper -> FAULT, recovers to IDLE after clear, never re-enables motion
    rig.robot.view.fault_bits = encode_fault_codes(["BUMPER"])
    rig.tick()
    assert rig.core.state is AgvState.FAULT
    rig.cmd(CommandName.CLEAR_FAULTS)
    rig.tick()
    assert rig.core.state is AgvState.IDLE and rig.robot.called("set_motion_enabled") == 1


def test_fault_interrupts_goal_which_can_be_resumed(rig: Rig) -> None:
    rig.cmd(CommandName.GOTO_POSE, x=3.0, y=0.0, theta=0.0)
    rig.robot.view.scan_age_s = 5.0  # LiDAR lost
    rig.tick()
    assert rig.core.state is AgvState.FAULT and "LIDAR-FAIL" in rig.core.alarms
    assert rig.robot.called("cancel_navigation") == 1
    rig.robot.view.scan_age_s = 0.1  # non-latching: recovers
    rig.tick()
    assert rig.core.state is AgvState.IDLE and "LIDAR-FAIL" not in rig.core.alarms
    assert rig.cmd(CommandName.RESUME).ok and rig.core.state is AgvState.RUNNING_MISSION
    assert rig.robot.calls[-1] == ("navigate_to", (3.0, 0.0, 0.0))


def test_base_driver_loss_faults(rig: Rig) -> None:
    rig.robot.view.base_age_s = 2.0
    rig.tick()
    assert rig.core.state is AgvState.FAULT and "ARDUINO-LINK" in rig.core.alarms


def test_goal_success_failure_and_pause(rig: Rig) -> None:
    assert rig.cmd(CommandName.GOTO_POSE, x=1.0, y=1.0).ok
    rig.robot.view.nav_result = NavResult.SUCCEEDED
    rig.tick()
    assert rig.core.state is AgvState.IDLE and any("reached" in e for e in rig.events())
    rig.cmd(CommandName.GOTO_POSE, x=5.0, y=1.0)
    assert rig.cmd(CommandName.PAUSE).ok and rig.core.state is AgvState.PAUSED
    rig.tick()
    assert rig.core.state is AgvState.PAUSED  # the cancel caused by pause does not end the task
    assert rig.cmd(CommandName.RESUME).ok
    rig.robot.view.nav_result = NavResult.FAILED
    rig.tick()
    assert rig.core.state is AgvState.IDLE and "NAV-GOAL-FAILED" in rig.core.alarms
    rig.robot.view.nav_result = NavResult.NONE
    rig.cmd(CommandName.GOTO_POSE, x=0.0, y=0.0)
    assert "NAV-GOAL-FAILED" not in rig.core.alarms  # cleared by the next goal


def test_goto_node_uses_route_graph(rig: Rig, tmp_path: Path) -> None:
    assert not rig.cmd(CommandName.GOTO_NODE, node_id="A").ok  # no graph
    graph = RouteGraph.model_validate({
        "graph_id": "hall", "version": 3, "map_id": "hall",
        "nodes": [{"id": "A", "x": 1.0, "y": 2.0, "heading": 0.5}, {"id": "B", "x": 4.0, "y": 2.0}],
        "lanes": [{"id": "AB", "from_node": "A", "to_node": "B", "width_m": 1.2, "speed_limit": 0.4}]}).with_checksum()
    put = ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.ROUTE_GRAPH, body=graph.to_doc(), user="eng",
                        role=Role.ENGINEER)
    assert rig.core.handle_config(put, rig.t).ok
    rig.robot.view.pose = (1.5, 2.0, 0.0)  # on lane AB
    assert rig.cmd(CommandName.GOTO_NODE, node_id="A").ok
    rig.tick()  # the route runs in agv_route: along lane AB with Nav2 FollowPath, not a free navigate_to
    assert rig.robot.called("navigate_to") == 0
    assert rig.robot.paths[-1][-1] == pytest.approx((1.0, 2.0, 0.5))
    assert rig.core.status().route_graph_version == 3
    # persisted: a new agent on the same store has the graph active
    again = AgentCore(7, FakeRobot(), ConfigStore(tmp_path / "config"), 0.0)
    assert again.graph is not None and again.graph.version == 3


def test_manual_control_lock_deadman_and_clamp(rig: Rig) -> None:
    assert rig.cmd(CommandName.ACQUIRE_CONTROL, role=Role.OPERATOR, session_id="s1").ok
    assert rig.core.state is AgvState.MANUAL
    assert not rig.cmd(CommandName.ACQUIRE_CONTROL, session_id="s2").ok  # lock
    other = TeleopMsg(session_id="s2", seq=1, vx=0.2, deadman=True)
    assert not rig.core.handle_teleop(other, rig.t)
    fast = TeleopMsg(session_id="s1", seq=2, vx=2.0, deadman=True)
    assert rig.core.handle_teleop(fast, rig.t)
    rig.tick()
    assert rig.robot.teleop[0] == pytest.approx(0.3)  # manual limit (rule 5)
    rig.tick(0.35)  # no teleop for > 300 ms
    assert rig.robot.teleop == (0.0, 0.0, 0.0)
    assert rig.core.handle_teleop(TeleopMsg(session_id="s1", seq=3, vx=0.1, deadman=False), rig.t)
    rig.tick()
    assert rig.robot.teleop == (0.0, 0.0, 0.0)  # dead-man released
    assert rig.cmd(CommandName.RELEASE_CONTROL, session_id="s1").ok and rig.core.state is AgvState.IDLE


def test_speed_limit_never_above_configured(rig: Rig) -> None:
    reply = rig.cmd(CommandName.SET_SPEED_LIMIT, role=Role.OPERATOR, speed_limit_m_s=3.0)
    assert reply.ok and reply.data["applied_m_s"] == pytest.approx(0.5)
    assert rig.robot.speed_limit == pytest.approx(0.5)
    assert not rig.cmd(CommandName.SET_SPEED_LIMIT, speed_limit_m_s=-1.0).ok


def test_roles_and_events(rig: Rig) -> None:
    rig.events()
    assert not rig.cmd(CommandName.HOME_STEERING, role=Role.OPERATOR).ok
    assert not rig.cmd(CommandName.REBOOT, role=Role.ENGINEER).ok
    events = rig.events()
    assert all("rejected" in e for e in events) and len(events) == 2  # every command is an event (audit)


def test_mapping_saves_stores_and_activates_map(rig: Rig) -> None:
    assert not rig.core.status().mapping
    assert rig.cmd(CommandName.START_MAPPING).ok and rig.robot.mapping
    assert rig.core.status().mapping
    reply = rig.cmd(CommandName.STOP_MAPPING, map_id="hall", name="Hall")
    assert reply.ok and reply.data["version"] == 1
    assert rig.robot.active_map == "hall" and rig.core.status().map_id == "hall"
    got = rig.core.handle_config(ConfigRequest(op=ConfigOp.GET, kind=ConfigKind.MAP, doc_id="hall"), rig.t)
    assert got.ok and isinstance(got.body, dict) and got.version == 1
    rig.cmd(CommandName.START_MAPPING)
    assert rig.cmd(CommandName.STOP_MAPPING, map_id="hall").data["version"] == 2
    assert rig.core.startup_map() is not None


def test_self_test_and_health(rig: Rig) -> None:
    reply = rig.cmd(CommandName.SELF_TEST)
    assert reply.ok, reply.message
    rig.robot.view.imu_age_s = math.inf
    reply = rig.cmd(CommandName.SELF_TEST)
    assert not reply.ok and "imu" in reply.message
    report = rig.core.health(SystemSample(cpu_pct=12.0, cpu_temp_c=85.0, mem_pct=40.0, disk_pct=10.0, uptime_s=5))
    assert report.cpu_temp_c == 85.0 and any(c.name == "cpu_temp" and c.level == "warn" for c in report.checks)


def test_alarm_messages_raise_and_clear(rig: Rig) -> None:
    rig.core.drain_outbox()
    rig.robot.view.fault_bits = encode_fault_codes(["IMU-FAIL"])  # non-stopping
    rig.tick()
    assert rig.core.state is AgvState.IDLE
    alarms = [m for m in rig.core.drain_outbox() if isinstance(m, AlarmMsg)]
    assert [(a.code, a.active) for a in alarms] == [("IMU-FAIL", True)]
    assert alarms[0].suggested_fix
    rig.robot.view.fault_bits = 0
    rig.tick()
    alarms = [m for m in rig.core.drain_outbox() if isinstance(m, AlarmMsg)]
    assert [(a.code, a.active) for a in alarms] == [("IMU-FAIL", False)]


def test_status_reflects_robot(rig: Rig) -> None:
    rig.robot.view.pose = (1.5, -2.0, 0.3)
    rig.robot.view.steering_rad = (0.1, -0.1)
    rig.tick()
    st = rig.core.status()
    assert (st.pose.x, st.pose.y, st.pose.theta) == (1.5, -2.0, 0.3)
    assert st.state is AgvState.IDLE and not st.motion_enabled and st.steering_rad == [0.1, -0.1]
    assert rig.core.info().name == "AGV-07"


def test_link_failover_event_and_weak_wifi_alarm(rig: Rig) -> None:
    from fleet_api.models import LinkInfo, LinkType

    rig.core.set_link(LinkInfo(type=LinkType.WIRED, ip="10.0.0.7"))
    rig.events()
    rig.core.set_link(LinkInfo(type=LinkType.WIFI, rssi_dbm=-60.0, ip="10.0.1.7"))
    assert any("wired -> wifi" in e for e in rig.events())
    rig.tick()
    assert "NETWORK-WEAK" not in rig.core.alarms and rig.core.status().link.type is LinkType.WIFI
    rig.core.set_link(LinkInfo(type=LinkType.WIFI, rssi_dbm=-82.0, ip="10.0.1.7"))
    rig.tick()
    assert "NETWORK-WEAK" in rig.core.alarms
    rig.core.set_link(LinkInfo(type=LinkType.WIRED, ip="10.0.0.7"))  # cable back: alarm clears
    rig.tick()
    assert "NETWORK-WEAK" not in rig.core.alarms


def test_video_on_demand_keepalive_and_expiry(rig: Rig) -> None:
    from fleet_api.models import LinkInfo, LinkType, VideoAction, VideoRequest

    rig.core.set_link(LinkInfo(type=LinkType.WIRED, ip="10.0.0.7"))
    reply = rig.core.handle_video(VideoRequest(camera="front", action=VideoAction.START), rig.t)
    assert reply.ok and reply.whep_url == "http://10.0.0.7:8889/agv_07_front/whep"
    assert not rig.core.handle_video(VideoRequest(camera="side", action=VideoAction.START), rig.t).ok
    rig.tick(10.0)
    assert rig.core.handle_video(VideoRequest(camera="front", action=VideoAction.KEEPALIVE), rig.t).ok
    rig.tick(10.0)
    assert rig.robot.called("stop_video") == 0  # kept alive
    rig.tick(6.0)  # 16 s since the last keepalive
    assert rig.robot.called("stop_video") == 1 and "front" not in rig.core.video_requests
    rig.core.handle_video(VideoRequest(camera="rear", action=VideoAction.START), rig.t)
    assert rig.core.handle_video(VideoRequest(camera="rear", action=VideoAction.STOP), rig.t).ok
    assert rig.robot.called("stop_video") == 2
    rig.robot.view.camera_ok["rear"] = False
    reply = rig.core.handle_video(VideoRequest(camera="rear", action=VideoAction.START), rig.t)
    assert not reply.ok and "no frames" in reply.message


def test_camera_and_hailo_alarms(tmp_path: Path) -> None:
    r = Rig(tmp_path, expect_hailo=True)
    r.tick(0.1)  # boot, then alarms are evaluated
    assert "HAILO-FAIL" in r.core.alarms  # detectors are "mock", not the Hailo
    r.robot.view.detector_backend = {"front": "hailo", "rear": "hailo"}
    r.tick()
    assert "HAILO-FAIL" not in r.core.alarms
    r.robot.view.camera_ok["front"] = False
    r.tick()
    assert "CAMERA-FAIL" in r.core.alarms and r.core.state is AgvState.IDLE  # cameras never stop the robot
    assert r.core.info().cameras == ["front", "rear"]


def test_boot_with_a_latched_mega_fault_completes_into_fault(tmp_path: Path) -> None:
    """After a Pi reboot the Mega still latches HEARTBEAT-LOST: boot ends at once in FAULT, which can be cleared (no
    90 s wait in BOOTING, which refuses CLEAR_FAULTS); motion stays disabled until enabled."""
    view = healthy_view()
    view.fault_bits = encode_fault_codes(["HEARTBEAT-LOST"])
    r = Rig(tmp_path, view)
    r.tick()
    assert r.core.state is AgvState.FAULT
    assert any("boot complete: Mega fault HEARTBEAT-LOST" in e for e in r.events())
    assert r.cmd(CommandName.CLEAR_FAULTS).ok
    r.tick()
    assert r.core.state is AgvState.IDLE and not r.robot.view.contactor_closed
    assert r.cmd(CommandName.ENABLE_MOTION).ok and r.robot.view.contactor_closed


def test_manual_control_ends_when_the_granting_pc_goes_silent(rig: Rig) -> None:
    rig.core.on_pc_heartbeat("pc-A", rig.t)
    assert rig.cmd(CommandName.ACQUIRE_CONTROL, role=Role.OPERATOR, session_id="s1").ok
    for _ in range(5):  # PC alive: control stays
        rig.tick(1.0)
        rig.core.on_pc_heartbeat("pc-A", rig.t)
    assert rig.core.state is AgvState.MANUAL
    rig.core.on_pc_heartbeat("pc-B", rig.t)  # a second backend instance starts (old one restarted / killed)
    rig.tick(9.0)
    assert rig.core.state is AgvState.MANUAL and rig.core.control_session == "s1"
    rig.core.on_pc_heartbeat("pc-B", rig.t)
    rig.tick(1.5)  # pc-A silent > control_pc_timeout_s (10 s)
    assert rig.core.state is AgvState.IDLE and rig.core.control_session == ""
    assert any("manual control ended (PC silent" in e for e in rig.events())
    assert not rig.core.handle_teleop(TeleopMsg(session_id="s1", seq=1, vx=0.1, deadman=True), rig.t)
    assert rig.cmd(CommandName.ACQUIRE_CONTROL, role=Role.OPERATOR, session_id="s2").ok  # the new PC takes over
    assert rig.core.control_pc == "pc-B"


def test_manual_control_without_pc_heartbeats_is_not_timed_out(rig: Rig) -> None:
    """No PC heartbeat ever heard (tests, direct API use): only the dead-man applies."""
    assert rig.cmd(CommandName.ACQUIRE_CONTROL, role=Role.OPERATOR, session_id="s1").ok
    rig.tick(60.0)
    assert rig.core.state is AgvState.MANUAL and rig.robot.teleop == (0.0, 0.0, 0.0)
    with pytest.raises(ValueError):
        AgentParams(control_pc_timeout_s=0.0)


def test_journal_records_events_logs_and_track(tmp_path: Path) -> None:
    """P4.2: events, logs >= info and track samples (1 s moving, 10 s idle, at every state change) are journaled."""
    from fleet_api.journal import Journal
    from fleet_api.models import JournalKind

    robot = FakeRobot(view=healthy_view())
    j = Journal(tmp_path / "journal")
    core = AgentCore(7, robot, ConfigStore(tmp_path / "config"), 1000.0, journal=j)
    t = 1000.0
    for _ in range(20 * 30):  # 30 s idle
        t += 0.05
        core.tick(t, robot.view)
    robot.view.velocity = (0.4, 0.0, 0.0)
    for _ in range(20 * 10):  # 10 s moving
        t += 0.05
        core.tick(t, robot.view)
    recs, _ = j.read(0, 1000)
    tracks = [r for r in recs if r.kind is JournalKind.TRACK]
    assert 3 <= len([r for r in tracks if r.stamp <= 1030.0]) <= 4  # at IDLE (boot done), then every 10 s
    assert 9 <= len([r for r in tracks if r.stamp > 1030.0]) <= 11  # every second while moving
    assert any(r.event is not None and r.event.message.startswith("BOOTING -> IDLE") for r in recs)
    assert any(r.log is not None and "booting" in r.log.message for r in recs)
    with pytest.raises(ValueError):
        AgentParams(journal_min_level="chatty")


def test_testbot_without_lidar_boots_and_drives(tmp_path: Path) -> None:
    view = healthy_view()
    view.scan_age_s = math.inf  # no LiDAR at all
    r = Rig(tmp_path, view, lidar_fitted=False, capabilities=("skid", "teleop", "vision"))
    r.tick()
    assert r.core.state is AgvState.IDLE and "LIDAR-FAIL" not in r.core.alarms
    assert r.cmd(CommandName.ACQUIRE_CONTROL, role=Role.OPERATOR, session_id="s1").ok
    assert r.core.handle_teleop(TeleopMsg(session_id="s1", seq=1, vx=2.0, deadman=True), r.t)
    r.tick()
    assert r.robot.teleop[0] == pytest.approx(0.3)  # same manual limit as the AGV
    r.tick(0.35)
    assert r.robot.teleop == (0.0, 0.0, 0.0)  # same dead-man
    health = {c.name: c for c in r.core.health(None).checks}
    assert health["lidar"].message.startswith("not fitted")


def auto_rig(tmp_path: Path) -> Rig:
    view = healthy_view()
    view.contactor_closed, view.scan_odom_age_s = True, 0.1
    r = Rig(tmp_path, view, scan_odometry=True)
    r.tick()
    r.core.on_pc_heartbeat("pc", r.t, 1)
    return r


def watch(r: Rig, seconds: float, apps: int = 1) -> None:
    for _ in range(round(seconds)):
        r.core.on_pc_heartbeat("pc", r.t, apps)
        r.tick(1.0)


def start_auto(r: Rig) -> None:
    v = r.robot.view
    v.nav_ready = False  # SLAM and Nav2 start
    res = r.cmd(CommandName.START_MAPPING, auto=True)
    assert res.ok, res.message
    assert r.core.state is AgvState.RUNNING_MISSION and r.core.mapping and v.frontiers is None
    watch(r, 2)
    assert r.robot.called("navigate_to") == 0
    v.nav_ready, v.frontiers, v.frontier_map = True, [Frontier(2.0, 1.0, 1.0, 2.2)], 1
    r.tick()
    assert r.robot.called("navigate_to") == 1
    v.nav_result = NavResult.ACTIVE
    watch(r, 1)
    assert r.core.status().auto_map is AutoMap.RUNNING and "unexplored" in r.core.status().auto_map_note


def test_auto_mapping_drives_until_the_map_is_complete_and_waits_for_saving(tmp_path: Path) -> None:
    r = auto_rig(tmp_path)
    start_auto(r)
    v = r.robot.view
    v.nav_result, v.frontiers = NavResult.SUCCEEDED, []
    for n in range(2, 6):
        v.frontier_map = n
        watch(r, 3)
    st = r.core.status()
    assert st.auto_map is AutoMap.DONE and st.mapping and r.core.state is AgvState.IDLE
    assert r.robot.called("navigate_to") == 1 and r.robot.called("stop_mapping") == 0
    assert any("auto mapping finished" in e for e in r.events())


@pytest.mark.parametrize(("what", "why", "state"), [
    ("estop", "soft E-stop", AgvState.ESTOP), ("stop_all", "soft E-stop", AgvState.ESTOP),
    ("bumper", "BUMPER", AgvState.FAULT), ("lidar", "LiDAR silent", AgvState.FAULT),
    ("motion", "motion was disabled", AgvState.IDLE), ("app", "no longer connected", AgvState.IDLE),
    ("pc", "no longer connected", AgvState.IDLE), ("slip", "no longer show", AgvState.IDLE),
    ("nav", "navigation stopped", AgvState.IDLE), ("cancel", "stopped by tester", AgvState.IDLE),
    ("pause", "paused by tester", AgvState.IDLE),
])
def test_auto_mapping_stops_and_stays_stopped(tmp_path: Path, what: str, why: str, state: AgvState) -> None:
    r = auto_rig(tmp_path)
    start_auto(r)
    v = r.robot.view
    cancelled = r.robot.called("cancel_navigation")
    seconds, apps = 1.0, 1
    if what == "estop":
        assert r.cmd(CommandName.SOFT_ESTOP).ok
    elif what == "stop_all":
        r.core.stop_all("tester", r.t)
    elif what == "bumper":
        v.fault_bits = encode_fault_codes(["BUMPER"])
    elif what == "lidar":
        v.scan_age_s = 5.0
    elif what == "motion":
        v.contactor_closed = False
    elif what == "app":
        seconds, apps = 6.0, 0  # backend runs, app closed
    elif what == "slip":
        v.scan_odom_ok, seconds = False, 3.0
    elif what == "nav":
        v.nav_ready = False
    elif what == "cancel":
        assert r.cmd(CommandName.CANCEL_MISSION).ok
    elif what == "pause":
        assert r.cmd(CommandName.PAUSE).ok
    if what == "pc":
        r.tick(6.0)
    else:
        watch(r, seconds, apps)
    st = r.core.status()
    assert st.auto_map is AutoMap.STOPPED and why in st.auto_map_note and st.state is state
    assert r.robot.called("cancel_navigation") > cancelled and st.mapping  # the map so far is kept
    # The cause goes away: it must not drive again.
    goals = r.robot.called("navigate_to")
    v.fault_bits, v.scan_age_s, v.contactor_closed, v.scan_odom_ok, v.nav_ready = 0, 0.1, True, True, True
    r.cmd(CommandName.RELEASE_ESTOP)
    for n in range(10, 20):
        v.frontier_map = n
        watch(r, 1)
    assert r.robot.called("navigate_to") == goals and r.core.state is AgvState.IDLE


def test_auto_mapping_is_refused_unless_everything_is_ready(tmp_path: Path) -> None:
    r = auto_rig(tmp_path)
    v = r.robot.view
    v.contactor_closed = False
    assert "enable motion" in r.cmd(CommandName.START_MAPPING, auto=True).message
    v.contactor_closed = True
    r.cmd(CommandName.ACQUIRE_CONTROL, session_id="s1")
    assert "manual control" in r.cmd(CommandName.START_MAPPING, auto=True).message
    r.cmd(CommandName.RELEASE_CONTROL, session_id="s1")
    assert not r.cmd(CommandName.START_MAPPING, role=Role.OPERATOR, auto=True).ok
    r.tick(6.0)
    assert "stay connected" in r.cmd(CommandName.START_MAPPING, auto=True).message
    assert not r.core.mapping and r.robot.called("start_mapping") == 0
    start_auto_after = r.core.on_pc_heartbeat("pc", r.t, 2)
    assert start_auto_after is None and r.cmd(CommandName.START_MAPPING, auto=True).ok
    assert not r.cmd(CommandName.ACQUIRE_CONTROL, session_id="s1").ok  # stop it first


def test_auto_mapping_continues_a_hand_made_map_and_saving_stops_it(tmp_path: Path) -> None:
    r = auto_rig(tmp_path)
    assert r.cmd(CommandName.START_MAPPING).ok and r.robot.called("start_mapping") == 1
    start_auto(r)
    assert r.robot.called("start_mapping") == 1
    assert r.cmd(CommandName.STOP_MAPPING, map_id="flat").ok
    assert r.core.state is AgvState.IDLE and not r.core.mapping and r.core.status().auto_map is AutoMap.OFF


def test_refused_goal_after_auto_mapping_leaves_the_robot_idle(tmp_path: Path) -> None:
    r = auto_rig(tmp_path)
    start_auto(r)
    r.robot.nav_accept = False
    assert not r.cmd(CommandName.GOTO_POSE, x=1.0, y=1.0, theta=0.0).ok
    r.tick()
    assert r.core.state is AgvState.IDLE and r.core.status().auto_map is AutoMap.STOPPED


def test_goal_is_given_up_when_the_scans_stop_matching(tmp_path: Path) -> None:
    r = auto_rig(tmp_path)
    v = r.robot.view
    assert r.cmd(CommandName.GOTO_POSE, x=1.0, y=1.0, theta=0.0).ok
    v.nav_result, v.scan_odom_ok = NavResult.ACTIVE, False
    r.tick(1.0)
    assert r.core.state is AgvState.RUNNING_MISSION  # one bad scan is nothing
    r.tick(1.5)
    assert r.core.state is AgvState.IDLE and r.robot.called("cancel_navigation") >= 1
    v.scan_odom_ok = True
    r.tick(3.0)
    assert r.core.state is AgvState.IDLE and r.robot.called("navigate_to") == 1


def test_testbot_with_lidar_maps_but_never_drives_itself(tmp_path: Path) -> None:
    view = healthy_view()
    r = Rig(tmp_path, view, autonomy=False, capabilities=("skid", "teleop", "slam", "vision"))
    r.tick()
    for nav_ready in (False, True):  # refused even if a Nav2 were running
        view.nav_ready = nav_ready
        res = r.cmd(CommandName.GOTO_POSE, x=1.0, y=1.0, theta=0.0)
        assert not res.ok and "manual drive only" in res.message
    view.nav_ready = view.nav_expected = False
    assert "switched off" in r.cmd(CommandName.START_MAPPING, auto=True).message
    assert r.cmd(CommandName.START_MAPPING).ok and r.core.mapping
    health = {c.name: c for c in r.core.health(None).checks}
    assert "manual drive only" in health["navigation"].message
    view.scan_age_s = 5.0  # a fitted LiDAR that goes silent stops this robot like the AGV
    r.tick()
    assert r.core.state is AgvState.FAULT and "LIDAR-FAIL" in r.core.alarms
