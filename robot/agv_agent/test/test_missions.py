"""Missions and goto_node through agv_route in the agent: lanes, zone locks, pause/resume, E-stop, progress."""

from pathlib import Path

import pytest
from fleet_api.formats import MissionProgram, RouteGraph
from fleet_api.models import AgvState, CommandName, ConfigKind, ConfigOp, ConfigRequest, MissionRunState, Role
from test_core import Rig

from agv_agent.robot import NavResult


def hall() -> RouteGraph:
    """A(0,0) - B(4,0) - C(8,0) with an intersection zone X on B-C; charger Q at (0,4) joined to A."""
    return RouteGraph.model_validate({
        "graph_id": "hall", "version": 1, "map_id": "hall",
        "nodes": [{"id": "A", "x": 0.0, "y": 0.0, "type": "station"}, {"id": "B", "x": 4.0, "y": 0.0},
                  {"id": "C", "x": 8.0, "y": 0.0, "type": "station"},
                  {"id": "Q", "x": 0.0, "y": 4.0, "type": "charger"}],
        "lanes": [{"id": "AB", "from": "A", "to": "B", "width_m": 1.2, "speed_limit": 0.5},
                  {"id": "BC", "from": "B", "to": "C", "width_m": 1.2, "speed_limit": 0.3, "lock_zone_id": "X"},
                  {"id": "AQ", "from": "A", "to": "Q", "width_m": 1.2, "speed_limit": 0.5}]}).with_checksum()


class MissionRig(Rig):
    def put(self, kind: ConfigKind, doc: dict[str, object]) -> None:
        req = ConfigRequest(op=ConfigOp.PUT, kind=kind, body=doc, user="eng", role=Role.ENGINEER)
        assert self.core.handle_config(req, self.t).ok

    def drive(self, seconds: float) -> None:
        """Tick; the fake controller reaches the end of each path it gets on the next tick."""
        for _ in range(max(1, round(seconds / 0.05))):
            v = self.robot.view
            if v.nav_result is NavResult.ACTIVE and self.robot.paths:
                v.pose = self.robot.paths[-1][-1]
                v.nav_result = NavResult.SUCCEEDED
            self.tick()


def make(tmp: Path, **params: object) -> MissionRig:
    r = MissionRig(tmp, **params)
    r.tick()
    assert r.core.state is AgvState.IDLE
    r.put(ConfigKind.ROUTE_GRAPH, hall().to_doc())
    return r


def loop_program() -> dict[str, object]:
    return MissionProgram.model_validate({
        "mission_id": "shuttle", "version": 1, "route_graph_id": "hall",
        "steps": [{"type": "go_to", "target": "C", "loaded_after": True},
                  {"type": "wait_for_signal", "target": "unloaded"},
                  {"type": "go_to", "target": "A", "loaded_after": False},
                  {"type": "loop", "value": 1}]}).with_checksum().to_doc()


def test_mission_runs_from_storage_with_progress(tmp_path: Path) -> None:
    r = make(tmp_path, traffic_mode="solo")
    r.put(ConfigKind.MISSION, loop_program())
    assert not r.cmd(CommandName.START_MISSION, role=Role.OPERATOR, mission_id="nope").ok
    assert r.cmd(CommandName.START_MISSION, role=Role.OPERATOR, mission_id="shuttle").ok
    assert r.core.state is AgvState.RUNNING_MISSION
    r.drive(1.0)
    st = r.core.status()
    assert st.mission.mission_id == "shuttle" and st.mission.step == 1 and st.loaded
    assert st.mission.state is MissionRunState.WAITING  # waiting for the "unloaded" signal at C
    assert r.core.path().poses == []  # nothing to drive while waiting
    assert r.cmd(CommandName.SIGNAL, role=Role.OPERATOR, name="unloaded").ok
    r.drive(1.0)
    assert r.core.state is AgvState.IDLE and not r.core.loaded
    assert r.core.status().mission.state is MissionRunState.DONE
    assert r.robot.view.pose[:2] == pytest.approx((0.0, 0.0))
    assert r.robot.speed_limit == pytest.approx(0.5)  # back to the AGV limit after the run
    assert any("shuttle complete" in e for e in r.events())


def test_peer_mode_without_traffic_manager_stops_before_zone(tmp_path: Path) -> None:
    r = make(tmp_path)  # default traffic_mode = peer, no site roster: zones are never granted
    assert r.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="C").ok
    r.drive(2.0)
    assert r.core.state is AgvState.RUNNING_MISSION
    # stop line: the footprint (0.45 m) 0.5 m clear of zone X's corridor (lane BC, half width 0.6 m) -> x <= 2.45
    assert 2.35 <= r.robot.view.pose[0] <= 2.45  # rule 7
    assert r.core.status().mission.state is MissionRunState.WAITING
    assert any("waiting for zone X" in e for e in r.events())


def test_pause_estop_and_explicit_resume(tmp_path: Path) -> None:
    r = make(tmp_path, traffic_mode="solo")
    assert r.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="C").ok
    r.tick()  # path sent, not driven yet
    assert r.cmd(CommandName.PAUSE, role=Role.OPERATOR).ok
    assert r.core.state is AgvState.PAUSED and r.core.status().mission.state is MissionRunState.PAUSED
    assert r.cmd(CommandName.RESUME, role=Role.OPERATOR).ok
    r.tick()
    assert r.cmd(CommandName.SOFT_ESTOP, role=Role.OPERATOR).ok
    assert r.core.status().mission.state is MissionRunState.PAUSED
    assert r.cmd(CommandName.RELEASE_ESTOP).ok
    r.drive(2.0)
    assert r.core.state is AgvState.IDLE  # never auto-resumes (rule 4)
    assert r.robot.view.pose[:2] == pytest.approx((0.0, 0.0))
    assert r.cmd(CommandName.RESUME, role=Role.OPERATOR).ok
    r.drive(2.0)
    assert r.core.state is AgvState.IDLE and r.robot.view.pose[:2] == pytest.approx((8.0, 0.0))


def test_cancel_and_failure(tmp_path: Path) -> None:
    r = make(tmp_path, traffic_mode="solo")
    assert r.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="C").ok
    r.tick()
    assert r.cmd(CommandName.CANCEL_MISSION, role=Role.OPERATOR).ok
    assert r.core.state is AgvState.IDLE and r.core.runner is None
    r.robot.view.pose = (20.0, 20.0, 0.0)  # off the graph
    assert r.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="C").ok
    r.tick()
    assert r.core.state is AgvState.IDLE and "NAV-GOAL-FAILED" in r.core.alarms
    assert any("not on the route graph" in e for e in r.events())


def test_mission_must_fit_the_graph_and_graph_swap_waits(tmp_path: Path) -> None:
    r = make(tmp_path, traffic_mode="solo")
    bad = MissionProgram.model_validate({"mission_id": "bad", "version": 1, "route_graph_id": "hall",
                                         "steps": [{"type": "go_to", "target": "Z9"}]}).with_checksum()
    req = ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.MISSION, body=bad.to_doc(), user="eng", role=Role.ENGINEER)
    reply = r.core.handle_config(req, r.t)
    assert not reply.ok and "unknown node Z9" in reply.message  # checked against the active graph on upload
    assert r.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="C").ok
    r.tick()
    v2 = hall().model_copy(update={"version": 2}).with_checksum()
    r.put(ConfigKind.ROUTE_GRAPH, v2.to_doc())
    activate = ConfigRequest(op=ConfigOp.ACTIVATE, kind=ConfigKind.ROUTE_GRAPH, doc_id="hall", user="eng",
                             role=Role.ENGINEER)
    assert r.core.handle_config(activate, r.t).ok
    assert r.core.graph is not None and r.core.graph.version == 1  # not swapped under the running mission
    r.drive(1.0)
    assert r.core.state is AgvState.IDLE and r.core.graph.version == 2


def test_auto_charge_when_idle_quiet_and_low(tmp_path: Path) -> None:
    r = make(tmp_path, traffic_mode="solo")
    r.robot.view.battery_pct = 20.0
    assert r.cmd(CommandName.ENABLE_MOTION).ok and r.robot.view.contactor_closed
    r.drive(30.0)
    assert r.core.state is AgvState.IDLE  # waits for a quiet minute (someone may be at the AGV)
    r.drive(31.0)
    assert r.core.status().mission.mission_id == "auto-charge"
    assert r.core.docked == "Q" and r.robot.view.pose[:2] == pytest.approx((0.0, 4.0))  # charger node Q
    assert r.core.state is AgvState.CHARGING
    r.robot.view.charging, r.robot.view.battery_pct = True, 81.0
    r.drive(0.5)
    assert r.core.state is AgvState.IDLE and r.core.docked == "Q"  # charged; stays at the charger
    r.drive(70.0)
    assert r.core.state is AgvState.IDLE  # docked: no new charging run
    assert r.cmd(CommandName.GOTO_POSE, x=1.0, y=1.0).ok is False  # docked: leave with a goto_node
    assert r.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="C").ok
    r.drive(2.0)
    assert r.core.docked == "" and r.robot.view.pose[:2] == pytest.approx((8.0, 0.0))


def test_no_auto_charge_right_after_estop_and_low_battery_refusals(tmp_path: Path) -> None:
    r = make(tmp_path, traffic_mode="solo")
    r.robot.view.battery_pct = 20.0
    assert r.cmd(CommandName.ENABLE_MOTION).ok
    r.drive(50.0)
    assert r.cmd(CommandName.SOFT_ESTOP, role=Role.OPERATOR).ok
    assert r.cmd(CommandName.RELEASE_ESTOP).ok
    assert r.cmd(CommandName.ENABLE_MOTION).ok
    r.drive(30.0)
    assert r.core.state is AgvState.IDLE and r.core.runner is None  # the quiet time restarted
    r.robot.view.battery_pct = 8.0
    r.put(ConfigKind.MISSION, loop_program())
    reply = r.cmd(CommandName.START_MISSION, role=Role.OPERATOR, mission_id="shuttle")
    assert not reply.ok and "charge first" in reply.message
    assert not r.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="C").ok
    assert r.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="Q").ok  # to a charger: allowed


def _rules_doc() -> dict[str, object]:
    from fleet_api.formats import DetectionRules
    return DetectionRules.model_validate({"version": 1, "rules": [
        {"name": "person-slow", "class_name": "person", "within_m": 8.0, "action": "slow", "speed_m_s": 0.2},
        {"name": "person-stop", "class_name": "person", "within_m": 2.0, "action": "stop", "hold_s": 0.5}]}).to_doc()


def _person(r: MissionRig, range_m: float) -> None:
    from fleet_api.models import Detection, DetectionsMsg
    det = Detection(class_name="person", score=0.9, x=590, y=200, w=100, h=300)
    r.core.set_perception({"front": DetectionsMsg(agv_id=7, camera="front", image_width=1280, image_height=720,
                                                  detections=[det])}, [(0.0, range_m)], r.t)


def test_detection_rules_slow_and_hold_a_route(tmp_path: Path) -> None:
    r = make(tmp_path, traffic_mode="solo")
    r.put(ConfigKind.DETECTION_RULES, _rules_doc())
    assert r.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="B").ok
    _person(r, 5.0)
    r.tick()
    assert r.robot.speed_limit == pytest.approx(0.2)  # lane speed 0.5 capped by the slow rule
    assert any("rule person-slow active" in e for e in r.events())
    _person(r, 1.5)
    r.tick(0.1)  # the alarm follows one cycle after the rule became active
    assert "DETECTION-STOP" in r.core.alarms and r.robot.called("cancel_navigation") >= 1
    assert r.core.status().mission.state is MissionRunState.WAITING
    r.drive(2.0)  # still the old detection, but it is stale after 1 s and the hold ends 0.5 s after the last match
    assert "DETECTION-STOP" not in r.core.alarms
    assert r.core.state is AgvState.IDLE and r.robot.view.pose[:2] == pytest.approx((4.0, 0.0))  # continued


def test_detection_rules_hold_free_goal_and_teleop(tmp_path: Path) -> None:
    r = make(tmp_path)
    r.put(ConfigKind.DETECTION_RULES, _rules_doc())
    assert r.cmd(CommandName.GOTO_POSE, x=2.0, y=0.0).ok
    navs = r.robot.called("navigate_to")
    _person(r, 1.0)
    r.tick()
    assert r.core.state is AgvState.RUNNING_MISSION and r.robot.called("cancel_navigation") == 1
    r.tick(2.0)  # clear: the goal is sent again, the AGV did not give up on it
    assert r.robot.called("navigate_to") == navs + 1 and r.core.state is AgvState.RUNNING_MISSION
    assert r.cmd(CommandName.CANCEL_MISSION, role=Role.OPERATOR).ok
    from fleet_api.models import TeleopMsg
    assert r.cmd(CommandName.ACQUIRE_CONTROL, role=Role.OPERATOR, session_id="s").ok
    _person(r, 5.0)
    r.core.handle_teleop(TeleopMsg(session_id="s", seq=1, vx=0.3, deadman=True), r.t)
    r.tick()
    assert r.robot.teleop[0] == pytest.approx(0.2)  # teleop capped by the slow rule too
