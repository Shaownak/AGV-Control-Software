"""End-to-end check of agv_agent through the fleet API only (acts like the PC backend). Runs in the dev container
against `agv.launch.py sim:=true` (see agent_e2e.sh). Exit code 0 = every step passed.

Steps: boot (no map) -> SLAM -> enable -> drive a goal -> teleop + dead-man -> save map (localization starts on it)
-> drive a goal localized on the saved map -> STOP ALL latches -> release (motion stays off) -> logs + health.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
import threading
import time
from typing import Any

from fleet_api import decode, encode, keys
from fleet_api.keys import Topic
from fleet_api.maps import MapDoc
from fleet_api.models import (
    AgvState,
    AgvStatus,
    CommandName,
    CommandReply,
    CommandRequest,
    ConfigKind,
    ConfigOp,
    ConfigReply,
    ConfigRequest,
    DetectionsMsg,
    EventMsg,
    HealthReport,
    LogChunk,
    LogQuery,
    Role,
    StopAllMsg,
    TeleopMsg,
    VideoAction,
    VideoReply,
    VideoRequest,
)
from fleet_api.session import ZenohSettings, open_session

AGV = 1
ENDPOINT = sys.argv[1] if len(sys.argv) > 1 else "tcp/127.0.0.1:7448"


class Pc:
    def __init__(self) -> None:
        self.s = open_session(ZenohSettings(connect=[ENDPOINT], multicast_scouting=False))
        self.lock = threading.Lock()
        self.status: AgvStatus | None = None
        self.health: HealthReport | None = None
        self.events: list[EventMsg] = []
        self.max_speed = 0.0
        self._subs = [
            self.s.declare_subscriber(keys.agv_key(AGV, Topic.STATUS), self._on_status),
            self.s.declare_subscriber(keys.agv_key(AGV, Topic.EVENT), self._on_event),
            self.s.declare_subscriber(keys.agv_key(AGV, Topic.HEALTH), self._on_health),
        ]

    def _on_status(self, sample: Any) -> None:
        st = decode(sample.payload.to_bytes(), AgvStatus)
        with self.lock:
            self.status = st
            self.max_speed = max(self.max_speed, math.hypot(st.velocity.vx, st.velocity.vy))

    def _on_event(self, sample: Any) -> None:
        with self.lock:
            self.events.append(decode(sample.payload.to_bytes(), EventMsg))

    def _on_health(self, sample: Any) -> None:
        with self.lock:
            self.health = decode(sample.payload.to_bytes(), HealthReport)

    def cmd(self, command: CommandName, role: Role = Role.ENGINEER, timeout: float = 30.0,
            **params: Any) -> CommandReply:
        req = CommandRequest(command=command, params=params, user="e2e", role=role)
        for r in self.s.get(keys.agv_key(AGV, Topic.CMD), payload=encode(req), timeout=timeout):
            if r.ok is not None:
                return decode(r.ok.payload.to_bytes(), CommandReply)
        raise AssertionError(f"no reply to {command.value}")

    def config(self, req: ConfigRequest) -> ConfigReply:
        for r in self.s.get(keys.agv_key(AGV, Topic.CONFIG), payload=encode(req), timeout=30.0):
            if r.ok is not None:
                return decode(r.ok.payload.to_bytes(), ConfigReply)
        raise AssertionError("no config reply")

    def wait(self, what: str, cond: Any, timeout: float) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self.lock:
                if self.status is not None and cond(self.status):
                    return
            time.sleep(0.1)
        with self.lock:
            st = self.status
        raise AssertionError(f"timeout waiting for {what}; last status: {st.state if st else None}")

    def drive(self, x: float, y: float, timeout: float = 150.0) -> float:
        t0 = time.monotonic()
        end = time.monotonic() + 90
        while True:  # right after a map switch Nav2 is still starting: the agent refuses goals until it is up
            reply = self.cmd(CommandName.GOTO_POSE, role=Role.OPERATOR, x=x, y=y, theta=0.0)
            if reply.ok or "navigation is not running" not in reply.message or time.monotonic() > end:
                break
            time.sleep(2)
        assert reply.ok, reply.message
        self.wait("RUNNING_MISSION", lambda s: s.state is AgvState.RUNNING_MISSION, 5)
        self.wait(f"goal ({x}, {y})", lambda s: s.state is not AgvState.RUNNING_MISSION, timeout)
        with self.lock:
            st = self.status
            reached = any(e.kind == "mission" and "reached" in e.message for e in self.events[-5:])
        assert st is not None and st.state is AgvState.IDLE and reached, f"goal ended in {st.state if st else '?'}"
        err = math.hypot(st.pose.x - x, st.pose.y - y)
        print(f"  goal ({x}, {y}) reached in {time.monotonic() - t0:.0f} s, pose error {err:.2f} m")
        assert err < 0.3
        return err


def step(name: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {name}", flush=True)


def main() -> int:
    pc = Pc()
    step("boot: waiting for IDLE (no map stored -> odom_only)")
    pc.wait("IDLE", lambda s: s.state is AgvState.IDLE, 120)
    assert pc.cmd(CommandName.PING, role=Role.OPERATOR).ok

    step("start mapping (slam_toolbox), enable motion")
    reply = pc.cmd(CommandName.START_MAPPING)
    assert reply.ok, reply.message
    assert not pc.cmd(CommandName.START_MAPPING).ok  # already running
    time.sleep(25)  # SLAM + Nav2 start in the background
    reply = pc.cmd(CommandName.ENABLE_MOTION, role=Role.OPERATOR)
    assert reply.ok, reply.message
    pc.wait("contactor closed", lambda s: s.motion_enabled, 10)

    step("drive a goal while mapping")
    pc.drive(4.0, 1.0)

    step("manual control: teleop 2 s at 0.25 m/s (clamped to 0.3), then dead-man")
    assert pc.cmd(CommandName.ACQUIRE_CONTROL, role=Role.OPERATOR, session_id="e2e").ok
    assert not pc.cmd(CommandName.ACQUIRE_CONTROL, role=Role.OPERATOR, session_id="other").ok
    for seq in range(40):
        pc.s.put(keys.agv_key(AGV, Topic.TELEOP), encode(TeleopMsg(session_id="e2e", seq=seq, vy=0.25, deadman=True)))
        time.sleep(0.05)
    with pc.lock:
        moving = pc.status is not None and abs(pc.status.velocity.vy) > 0.1
    assert moving, "teleop did not move the AGV sideways"
    time.sleep(1.5)  # no teleop -> dead-man -> stop
    with pc.lock:
        assert pc.status is not None and math.hypot(pc.status.velocity.vx, pc.status.velocity.vy) < 0.03
    assert pc.cmd(CommandName.RELEASE_CONTROL, role=Role.OPERATOR, session_id="e2e").ok
    print("  teleop moved the AGV sideways and the dead-man stopped it")

    step("stop mapping: save as 'hall', download it")
    reply = pc.cmd(CommandName.STOP_MAPPING, map_id="hall", name="Hall")
    assert reply.ok, reply.message
    got = pc.config(ConfigRequest(op=ConfigOp.GET, kind=ConfigKind.MAP, doc_id="hall"))
    assert got.ok and isinstance(got.body, dict)
    doc = MapDoc.model_validate(got.body)
    assert doc.checksum_ok() and doc.version == 1
    print(f"  map hall v1: {doc.width} x {doc.height} px, {doc.size_m[0]:.1f} x {doc.size_m[1]:.1f} m")
    pc.wait("localized on hall", lambda s: s.map_id == "hall" and s.localization_score > 0.3, 120)
    end = time.monotonic() + 60
    while time.monotonic() < end:  # Nav2 back up after the restart
        with pc.lock:
            nav = next((c for c in pc.health.checks if c.name == "navigation"), None) if pc.health else None
        if nav is not None and nav.level == "ok":
            break
        time.sleep(0.5)
    else:
        raise AssertionError("navigation did not come back after switching to localization")
    pc.cmd(CommandName.ENABLE_MOTION, role=Role.OPERATOR)  # re-request after the navigation restart
    pc.wait("contactor closed", lambda s: s.motion_enabled, 10)

    step("drive a goal localized on the saved map (AMCL)")
    pc.drive(1.0, 0.5)

    step("STOP ALL latches; enable refused; operator cannot release; engineer releases, motion stays off")
    pc.s.put(keys.STOP_ALL, encode(StopAllMsg(user="e2e", reason="test")))
    pc.wait("ESTOP", lambda s: s.state is AgvState.ESTOP and s.estop_latched and not s.motion_enabled, 5)
    assert not pc.cmd(CommandName.ENABLE_MOTION, role=Role.OPERATOR).ok
    assert not pc.cmd(CommandName.RELEASE_ESTOP, role=Role.OPERATOR).ok
    assert pc.cmd(CommandName.RELEASE_ESTOP).ok
    pc.wait("IDLE after release", lambda s: s.state is AgvState.IDLE, 5)
    time.sleep(2)
    with pc.lock:
        assert pc.status is not None and not pc.status.motion_enabled  # never auto-resumes

    step("video on demand + detections (synthetic cameras, simulated detector)")
    seen: list[DetectionsMsg] = []
    det_sub = pc.s.declare_subscriber(keys.agv_key(AGV, Topic.DETECTIONS, "front"),
                                      lambda smp: seen.append(decode(smp.payload.to_bytes(), DetectionsMsg)))
    time.sleep(2.0)
    assert seen and any(d.class_name == "person" for d in seen[-1].detections), "no person detections"
    print(f"  {len(seen)} detection messages in 2 s, classes {sorted({d.class_name for d in seen[-1].detections})}")
    det_sub.undeclare()

    def video(action: VideoAction) -> VideoReply:
        req = VideoRequest(camera="front", action=action)
        for r in pc.s.get(keys.agv_key(AGV, Topic.VIDEO), payload=encode(req), timeout=10):
            if r.ok is not None:
                return decode(r.ok.payload.to_bytes(), VideoReply)
        raise AssertionError("no video reply")

    def publishing() -> bool:
        cmd = ["ffprobe", "-v", "error", "-rtsp_transport", "tcp", "-show_entries", "stream=codec_name,width,height",
               "-of", "csv=p=0", "rtsp://127.0.0.1:8554/agv_01_front"]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        return out.returncode == 0 and "h264" in out.stdout

    assert not publishing(), "stream must not run before anyone asks"
    rep = video(VideoAction.START)
    assert rep.ok, rep.message
    print(f"  WHEP URL: {rep.whep_url}")
    end = time.monotonic() + 15
    while not publishing() and time.monotonic() < end:
        time.sleep(1)
    assert publishing(), "stream not published to MediaMTX"
    print("  H.264 stream published to MediaMTX while requested")
    time.sleep(20)  # no keepalive: the agent stops the stream after 15 s
    assert not publishing(), "stream still running without a viewer"
    print("  stream stopped by itself after the keepalive timeout")

    step("logs and health")
    chunks = [decode(r.ok.payload.to_bytes(), LogChunk) for r in pc.s.get(
        keys.agv_key(AGV, Topic.LOGS), payload=encode(LogQuery(since=0.0)), timeout=10) if r.ok is not None]
    assert sum(len(c.records) for c in chunks) > 10
    with pc.lock:
        health = pc.health
        commands = sum(1 for e in pc.events if e.kind == "command")
    assert health is not None
    bad = [f"{c.name}: {c.message}" for c in health.checks if c.level == "error"]
    print(f"  {commands} command events received; health errors: {bad or 'none'}")
    assert not bad
    print(f"  max reported speed {pc.max_speed:.2f} m/s")
    assert pc.max_speed <= 0.52
    print("ALL STEPS PASSED")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except AssertionError as exc:
        print(f"FAILED: {exc}", flush=True)
        code = 1
    sys.stdout.flush()
    os._exit(code)  # don't wait for Zenoh background threads
