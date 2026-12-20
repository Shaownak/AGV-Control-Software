"""Drives the simulated self-driving test bot like the PC and checks it against the simulator's true position.

Usage: testbot_auto_e2e.py <zenoh endpoint> <world.yaml> [all|drive|stops]. Started by testbot_auto_check.sh.
drive = auto map, save, goal, route; stops = wall, app closed, STOP ALL.
"""

from __future__ import annotations

import itertools
import math
import sys
import threading
import time
from typing import Any

import cv2
import numpy as np
import rclpy
import yaml
from agent_e2e import Pc, step
from fleet_api import encode, keys
from fleet_api.formats import RouteGraph
from fleet_api.maps import MapDoc
from fleet_api.models import (
    AgvState,
    AutoMap,
    CommandName,
    ConfigKind,
    ConfigOp,
    ConfigRequest,
    PcHeartbeat,
    Role,
)
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry

BODY = (0.40, 0.32)
MAX_SPEED = 0.15


class Truth:
    """True pose in the world and the smallest gap between the body and any wall or box."""

    def __init__(self, world_file: str) -> None:
        with open(world_file, encoding="utf-8") as f:
            w = yaml.safe_load(f)
        self.start = w["start_pose"]
        pts = []
        lines = [list(itertools.pairwise(wall)) for wall in w["walls"]]
        boxes = [[((a, b), (c, b)), ((c, b), (c, d)), ((c, d), (a, d)), ((a, d), (a, b))] for a, b, c, d in w["boxes"]]
        for (x0, y0), (x1, y1) in (s for group in (*lines, *boxes) for s in group):
            n = max(2, round(math.hypot(x1 - x0, y1 - y0) / 0.02))
            pts.append(np.column_stack([np.linspace(x0, x1, n), np.linspace(y0, y1, n)]))
        self.obstacles = np.vstack(pts)
        self.size = (max(p[0] for p in w["walls"][0]), max(p[1] for p in w["walls"][0]))
        self.pose = tuple(self.start)
        self.speed = 0.0
        self.top_speed = 0.0
        self.gap = math.inf
        rclpy.init()
        self.node = rclpy.create_node("truth")
        self.node.create_subscription(Odometry, "/agv_01/sim/truth_odom", self._on, 10)
        self.cmd = self.node.create_publisher(Twist, "/agv_01/cmd_vel_smoothed", 10)
        threading.Thread(target=rclpy.spin, args=(self.node,), daemon=True).start()

    def _on(self, m: Any) -> None:
        p, q = m.pose.pose.position, m.pose.pose.orientation
        sx, sy, st = self.start
        c, s = math.cos(st), math.sin(st)
        self.pose = (sx + c * p.x - s * p.y, sy + s * p.x + c * p.y, st + 2 * math.atan2(q.z, q.w))
        self.speed = abs(m.twist.twist.linear.x) + abs(m.twist.twist.angular.z)
        self.top_speed = max(self.top_speed, abs(m.twist.twist.linear.x))
        x, y, t = self.pose
        d = self.obstacles - np.array([x, y])
        fx = np.abs(d[:, 0] * math.cos(t) + d[:, 1] * math.sin(t)) - BODY[0] / 2
        fy = np.abs(-d[:, 0] * math.sin(t) + d[:, 1] * math.cos(t)) - BODY[1] / 2
        gap = np.hypot(np.maximum(fx, 0), np.maximum(fy, 0)) + np.minimum(np.maximum(fx, fy), 0)
        self.gap = min(self.gap, float(gap.min()))

    def to_map(self, x: float, y: float) -> tuple[float, float]:
        """World -> SLAM map (its origin is the start pose)."""
        dx, dy, t = x - self.start[0], y - self.start[1], self.start[2]
        return dx * math.cos(t) + dy * math.sin(t), -dx * math.sin(t) + dy * math.cos(t)


class Watcher:
    """The PC heartbeat with an open app."""

    def __init__(self, pc: Pc) -> None:
        self.pc, self.apps, self.on = pc, 1, True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while self.on:
            self.pc.s.put(keys.PC_HEARTBEAT, encode(PcHeartbeat(instance_id="auto-e2e", apps=self.apps)))
            time.sleep(1.0)


def check(ok: bool, text: str) -> None:
    print(("  PASS " if ok else "  FAIL ") + text, flush=True)
    if not ok:
        raise AssertionError(text)


def start_auto(pc: Pc) -> None:
    r = pc.cmd(CommandName.START_MAPPING, auto=True)
    assert r.ok, r.message
    pc.wait("auto mapping running", lambda s: s.auto_map is AutoMap.RUNNING, 90)


def stands_within(truth: Truth, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if truth.speed < 1e-3:
            time.sleep(0.5)
            if truth.speed < 1e-3:
                return True
        time.sleep(0.1)
    return False


def position_error(pc: Pc, truth: Truth) -> float:
    st = pc.status
    assert st is not None
    x, y = truth.to_map(truth.pose[0], truth.pose[1])
    return math.hypot(st.pose.x - x, st.pose.y - y)


def main() -> int:
    pc, truth = Pc(), Truth(sys.argv[2])
    watcher = Watcher(pc)
    step("boot")
    pc.wait("IDLE", lambda s: s.state is AgvState.IDLE, 180)
    time.sleep(2)
    check(not pc.cmd(CommandName.START_MAPPING, auto=True).ok, "refused while motion is off")
    assert pc.cmd(CommandName.ENABLE_MOTION, role=Role.OPERATOR).ok
    pc.wait("motion enabled", lambda s: s.motion_enabled, 10)

    part = sys.argv[3] if len(sys.argv) > 3 else "all"
    if part in ("all", "drive"):
        check_drive(pc, truth)
    if part in ("all", "stops"):
        check_stops(pc, truth, watcher)
    print("ALL PASS")
    return 0


def check_drive(pc: Pc, truth: Truth) -> None:
    step("auto mapping of the flat")
    t0 = time.monotonic()
    start_auto(pc)
    note, worst = "", 0.0
    while (st := pc.status) is not None and st.auto_map is AutoMap.RUNNING and time.monotonic() - t0 < 900:
        if st.auto_map_note != note:
            note = st.auto_map_note
            print(f"  {time.monotonic() - t0:4.0f} s at {truth.pose[0]:.1f} {truth.pose[1]:.1f}: {note}", flush=True)
        worst = max(worst, position_error(pc, truth))
        time.sleep(0.5)
    st = pc.status
    print(f"  {time.monotonic() - t0:.0f} s, {st.auto_map.value}: {st.auto_map_note}")
    print(f"  smallest gap {truth.gap:.3f} m, top speed {truth.top_speed:.3f} m/s, position error <= {worst:.2f} m")
    check(st.auto_map is AutoMap.DONE and st.state is AgvState.IDLE, "finished by itself")
    check(truth.gap > 0.02, "touched nothing")
    check(truth.top_speed <= MAX_SPEED + 0.005, "never faster than 0.15 m/s")
    check(worst < 0.35, "always knew where it was (wheels report 30 % too much)")

    step("save the map")
    r = pc.cmd(CommandName.STOP_MAPPING, map_id="flat")
    assert r.ok, r.message
    got = pc.config(ConfigRequest(op=ConfigOp.GET, user="e2e", role=Role.ENGINEER, kind=ConfigKind.MAP, doc_id="flat"))
    assert got.ok and got.body is not None, got.message
    doc = MapDoc.model_validate(got.body)
    img = cv2.imdecode(np.frombuffer(doc.image_png, np.uint8), cv2.IMREAD_GRAYSCALE)
    h, w = img.shape
    x, y = np.meshgrid(np.arange(0.3, truth.size[0] - 0.25, 0.1), np.arange(0.3, truth.size[1] - 0.25, 0.1))
    mx, my = np.array([truth.to_map(a, b) for a, b in zip(x.ravel(), y.ravel(), strict=True)]).T
    col = ((mx - doc.origin.x) / doc.resolution_m).astype(int)
    row = h - 1 - ((my - doc.origin.y) / doc.resolution_m).astype(int)
    inside = (col >= 0) & (col < w) & (row >= 0) & (row < h)
    seen = np.zeros(len(col), bool)
    seen[inside] = np.abs(img[row[inside], col[inside]].astype(int) - 205) > 3
    print(f"  {seen.mean() * 100:.0f} % of the flat is on the map (furniture insides cannot be)")
    check(seen.mean() > 0.85, "all rooms mapped")

    step("drive to a point in another room on the saved map")
    time.sleep(8)
    pc.drive(*truth.to_map(1.5, 4.4), timeout=240)
    err = math.hypot(truth.pose[0] - 1.5, truth.pose[1] - 4.4)
    check(err < 0.3, f"really stands {err:.2f} m from the point")

    step("drive a route")
    nodes = {"A": (1.5, 4.4), "B": (1.65, 2.9), "C": (3.9, 2.7)}
    graph = RouteGraph.model_validate({
        "graph_id": "flat", "version": 1, "map_id": "flat",
        "nodes": [{"id": k, "type": "waypoint", "x": truth.to_map(*v)[0], "y": truth.to_map(*v)[1]}
                  for k, v in nodes.items()],
        "lanes": [{"id": f"{a}{b}", "from": a, "to": b, "width_m": 0.8, "speed_limit": 0.5}
                  for a, b in (("A", "B"), ("B", "C"))]}).with_checksum()
    for op, body in ((ConfigOp.PUT, graph.to_doc()), (ConfigOp.ACTIVATE, None)):
        r = pc.config(ConfigRequest(op=op, kind=ConfigKind.ROUTE_GRAPH, doc_id="flat", version=1, body=body,
                                    user="e2e", role=Role.ENGINEER))
        assert r.ok, r.message
    r = pc.cmd(CommandName.GOTO_NODE, role=Role.OPERATOR, node_id="C")
    assert r.ok, r.message
    pc.wait("route running", lambda s: s.state is AgvState.RUNNING_MISSION, 5)
    pc.wait("route done", lambda s: s.state is not AgvState.RUNNING_MISSION, 240)
    err = math.hypot(truth.pose[0] - nodes["C"][0], truth.pose[1] - nodes["C"][1])
    check(err < 0.35, f"route ended {err:.2f} m from its end")
    check(truth.gap > 0.02 and truth.top_speed <= MAX_SPEED + 0.005,
          f"gap {truth.gap:.3f} m, {truth.top_speed:.3f} m/s")


def check_stops(pc: Pc, truth: Truth, watcher: Watcher) -> None:
    step("close the app while it maps by itself")
    start_auto(pc)
    pc.wait("driving", lambda s: math.hypot(s.velocity.vx, s.velocity.wz) > 0.05, 60)
    watcher.apps = 0
    pc.wait("stopped", lambda s: s.auto_map is AutoMap.STOPPED, 8)
    check(stands_within(truth, 2), f"stands still: {pc.status.auto_map_note}")
    watcher.apps = 1
    time.sleep(5)
    check(truth.speed < 1e-3 and pc.status.auto_map is AutoMap.STOPPED, "stays stopped when the app is back")

    step("STOP while it drives")
    start_auto(pc)
    pc.wait("driving", lambda s: math.hypot(s.velocity.vx, s.velocity.wz) > 0.05, 60)
    assert pc.cmd(CommandName.SOFT_ESTOP, role=Role.OPERATOR).ok
    check(stands_within(truth, 1.0), "stands still within a second")
    check(pc.status.state is AgvState.ESTOP, "E-stop latched")
    assert pc.cmd(CommandName.RELEASE_ESTOP).ok
    time.sleep(3)
    check(truth.speed < 1e-3 and pc.status.auto_map is AutoMap.STOPPED, "stays stopped after the release")
    assert pc.cmd(CommandName.ENABLE_MOTION, role=Role.OPERATOR).ok
    pc.wait("motion enabled", lambda s: s.motion_enabled, 10)

    step("push it at a wall: the collision monitor must stop it")
    msg = Twist()
    msg.linear.x = 0.15
    end = time.monotonic() + 45
    while time.monotonic() < end:
        truth.cmd.publish(msg)
        time.sleep(0.05)
    check(truth.gap > 0.02 and truth.speed < 0.01, f"stopped with {truth.gap:.3f} m to spare")


if __name__ == "__main__":
    try:
        code = main()
    except AssertionError as exc:
        print(f"FAILED: {exc}", flush=True)
        code = 1
    sys.stdout.flush()
    import os

    os._exit(code)  # zenoh and rclpy threads
