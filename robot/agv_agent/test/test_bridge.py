"""The agent bridge over real Zenoh on loopback, driven like the PC backend drives an AGV."""

import itertools
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fleet_api import decode, encode, keys
from fleet_api.journal import Journal
from fleet_api.keys import Topic
from fleet_api.models import (
    AgvInfo,
    AgvState,
    AgvStatus,
    AlarmMsg,
    CommandName,
    CommandReply,
    CommandRequest,
    ConfigKind,
    ConfigOp,
    ConfigReply,
    ConfigRequest,
    EventMsg,
    HealthReport,
    JournalChunk,
    JournalKind,
    JournalQuery,
    LiveMapMsg,
    LogChunk,
    LogQuery,
    Role,
    StopAllMsg,
    TeleopMsg,
)
from fleet_api.params import ParamSet
from fleet_api.session import ZenohSettings, open_session

from agv_agent.bridge import BridgeRates, FleetBridge
from agv_agent.config_store import ConfigStore
from agv_agent.core import AgentCore
from agv_agent.maps import grid_to_live_map
from agv_agent.robot import HOMED, FakeRobot, RobotView

PORT = 17_461
_ports = itertools.count(PORT)  # a fresh port per test: a closed Zenoh session may linger briefly


class Agent:
    """Core + bridge + a loop thread, like node.py without ROS."""

    def __init__(self, tmp: Path, port: int = PORT) -> None:
        view = RobotView(base_age_s=0.05, base_link_ready=True, homing_state=(HOMED, HOMED), scan_age_s=0.1,
                         odom_age_s=0.02, imu_age_s=0.02, nav_ready=True, pose_ok=True, battery_pct=70.0,
                         camera_ok={"front": True, "rear": True}, vision_age_s=0.5)
        self.robot = FakeRobot(view=view)
        self.lock = threading.RLock()
        self.core = AgentCore(3, self.robot, ConfigStore(tmp / "cfg"), time.time(),
                              journal=Journal(tmp / "journal"))
        self.bridge = FleetBridge(self.core, ZenohSettings(listen=[f"tcp/127.0.0.1:{port}"], multicast_scouting=False),
                                  self.lock, BridgeRates(loop_hz=20.0))
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            with self.lock:
                self.core.tick(time.time(), self.robot.view)
                self.bridge.publish(None, None, None)
            self._stop.wait(0.05)

    def start(self) -> None:
        self.bridge.start()
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        self.bridge.stop()


@pytest.fixture
def agent_and_pc(tmp_path: Path) -> Iterator[tuple[Agent, Any]]:
    port = next(_ports)
    agent = Agent(tmp_path, port)
    agent.start()
    pc = open_session(ZenohSettings(connect=[f"tcp/127.0.0.1:{port}"], multicast_scouting=False))
    time.sleep(0.5)
    yield agent, pc
    pc.close()
    agent.stop()


def _query(pc: Any, topic: Topic, req: Any, model: type, timeout: float = 3.0) -> Any:
    out = [decode(r.ok.payload.to_bytes(), model) for r in pc.get(keys.agv_key(3, topic), payload=encode(req),
                                                                   timeout=timeout) if r.ok is not None]
    assert out, f"no reply on {topic}"
    return out


def _cmd(pc: Any, command: CommandName, role: Role = Role.ENGINEER, **params: Any) -> CommandReply:
    req = CommandRequest(command=command, params=params, user="pytest", role=role)
    reply = _query(pc, Topic.CMD, req, CommandReply)[0]
    assert reply.request_id == req.request_id
    return reply  # type: ignore[no-any-return]


def test_publications_commands_teleop_and_stop_all(agent_and_pc: tuple[Agent, Any]) -> None:
    agent, pc = agent_and_pc
    got: dict[str, list[Any]] = {"status": [], "info": [], "health": [], "event": [], "alarm": []}
    lock = threading.Lock()
    models = {"status": AgvStatus, "info": AgvInfo, "health": HealthReport, "event": EventMsg, "alarm": AlarmMsg}

    def sub(topic: str) -> Any:
        def cb(sample: Any) -> None:
            with lock:
                got[topic].append(decode(sample.payload.to_bytes(), models[topic]))
        return pc.declare_subscriber(keys.agv_key(3, Topic(topic)), cb)

    subs = [sub(t) for t in got]
    liveliness = pc.liveliness().get(keys.agv_key(3, Topic.ALIVE), timeout=2.0)
    assert any(r.ok is not None for r in liveliness)
    time.sleep(1.5)
    with lock:
        assert len(got["status"]) >= 10 and got["status"][-1].state is AgvState.IDLE  # ~10 Hz
        assert got["info"] and got["health"]

    assert _cmd(pc, CommandName.PING).message == "pong"
    assert _cmd(pc, CommandName.ENABLE_MOTION).ok
    assert _cmd(pc, CommandName.ACQUIRE_CONTROL, session_id="ui-1").ok
    teleop = TeleopMsg(session_id="ui-1", seq=1, vx=0.2, deadman=True)
    pc.put(keys.agv_key(3, Topic.TELEOP), encode(teleop))
    time.sleep(0.15)
    assert agent.robot.teleop[0] == pytest.approx(0.2)
    time.sleep(0.4)  # no more teleop -> dead-man
    assert agent.robot.teleop == (0.0, 0.0, 0.0)

    pc.put(keys.STOP_ALL, encode(StopAllMsg(user="op", reason="test")))
    time.sleep(0.3)
    with lock:
        assert got["status"][-1].state is AgvState.ESTOP and got["status"][-1].estop_latched
        assert any(a.code == "ESTOP-SOFT" and a.active for a in got["alarm"])
        kinds = [e.data.get("command") for e in got["event"] if e.kind == "command"]
    assert {"enable_motion", "acquire_control", "soft_estop"} <= set(kinds)
    for s in subs:
        s.undeclare()


def test_config_and_logs(agent_and_pc: tuple[Agent, Any]) -> None:
    _, pc = agent_and_pc
    put = ConfigRequest(op=ConfigOp.PUT, kind=ConfigKind.PARAMS, doc_id="tuning", version=2,
                        body=ParamSet(params_version=2, values={"drive.track_m": 0.41}).to_doc(), user="eng",
                        role=Role.ENGINEER)
    assert _query(pc, Topic.CONFIG, put, ConfigReply)[0].ok
    lst = _query(pc, Topic.CONFIG, ConfigRequest(op=ConfigOp.LIST, kind=ConfigKind.PARAMS), ConfigReply)[0]
    assert [(i.doc_id, i.version) for i in lst.items] == [("tuning", 2)]
    old = put.model_copy(update={"version": 1, "request_id": "r2",
                                 "body": ParamSet(params_version=1).to_doc()})
    assert not _query(pc, Topic.CONFIG, old, ConfigReply)[0].ok  # older version refused
    chunks = _query(pc, Topic.LOGS, LogQuery(since=0.0), LogChunk)
    assert any("booting" in r.message for c in chunks for r in c.records)


def test_video_and_detections_over_zenoh(agent_and_pc: tuple[Agent, Any]) -> None:
    from fleet_api.models import Detection, DetectionsMsg, VideoAction, VideoReply, VideoRequest

    agent, pc = agent_and_pc
    got: list[DetectionsMsg] = []
    sub = pc.declare_subscriber(keys.agv_key(3, Topic.DETECTIONS, "front"),
                                lambda s: got.append(decode(s.payload.to_bytes(), DetectionsMsg)))
    det = DetectionsMsg(agv_id=3, camera="front", image_width=1280, image_height=720,
                        detections=[Detection(class_name="person", score=0.9, x=10, y=20, w=30, h=60)])
    # The new subscription takes a moment to reach the agent's session: publish until it arrives (<= 5 Hz).
    deadline = time.monotonic() + 5.0
    while not got and time.monotonic() < deadline:
        with agent.lock:
            for _ in range(4):
                agent.bridge.publish(None, None, None, {"front": det})
        time.sleep(0.1)
    assert got and got[0].detections[0].class_name == "person"
    reply = _query(pc, Topic.VIDEO, VideoRequest(camera="front", action=VideoAction.START), VideoReply)[0]
    assert reply.ok and reply.whep_url.endswith("/agv_07_front/whep")
    sub.undeclare()


def test_journal_upload_after_cursor(agent_and_pc: tuple[Agent, Any]) -> None:
    """P4.2: the PC reads the AGV's journal (events, logs, track) after its cursor."""
    agent, pc = agent_and_pc
    time.sleep(0.3)
    journal = agent.core.journal
    assert journal is not None
    first = _query(pc, Topic.JOURNAL, JournalQuery(after_seq=0, max_records=3), JournalChunk)[0]
    assert first.journal_id == journal.journal_id and first.more
    assert [r.seq for r in first.records] == [1, 2, 3]
    rest = _query(pc, Topic.JOURNAL, JournalQuery(after_seq=3), JournalChunk)[0]
    assert rest.records and rest.records[0].seq == 4 and not rest.more
    recs = first.records + rest.records
    assert any(r.kind is JournalKind.LOG and r.log is not None and "booting" in r.log.message for r in recs)
    assert any(r.kind is JournalKind.EVENT and r.event is not None and r.event.kind == "state" for r in recs)
    assert any(r.kind is JournalKind.TRACK and r.track is not None and r.track.state.value == "IDLE" for r in recs)
    assert rest.last_seq >= rest.records[-1].seq and rest.first_seq == 1


def test_live_map_goes_out_once_per_update(agent_and_pc: tuple[Agent, Any]) -> None:
    agent, pc = agent_and_pc
    got: list[LiveMapMsg] = []
    sub = pc.declare_subscriber(keys.agv_key(3, Topic.LIVE_MAP),
                                lambda s: got.append(decode(s.payload.to_bytes(), LiveMapMsg)))
    time.sleep(0.3)
    msg = grid_to_live_map(3, 7.0, 2, 1, 0.05, 0.0, 0.0, [0, 100])
    with agent.lock:
        agent.bridge.publish(None, None, None, live_map=msg)
    time.sleep(0.5)
    sub.undeclare()
    assert got == [msg]
