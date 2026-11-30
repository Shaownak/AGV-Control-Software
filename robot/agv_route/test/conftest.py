"""Test helpers: a kinematic fake robot that drives along the last path at the speed limit."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import pytest
from agv_route.context import Board, Context, NavStatus, RobotSnapshot
from agv_route.params import RouteParams
from agv_route.path import PathPose
from agv_route.planner import RoutePlanner
from agv_route.traffic import SoloTraffic, TrafficPort
from fleet_api.formats import RouteGraph


@dataclass
class SimRobot:
    pose: tuple[float, float, float] = (0.0, 0.0, 0.0)
    path: list[PathPose] = field(default_factory=list)
    target: int = 0
    nav: NavStatus = NavStatus.NONE
    nav_message: str = ""
    speed: float = 0.5
    paths: list[list[PathPose]] = field(default_factory=list)
    headings: list[bool] = field(default_factory=list)
    speeds: list[float] = field(default_factory=list)
    cancels: int = 0
    fail_next: bool = False
    battery_pct: float = 80.0
    charging: bool = False
    dock_status: NavStatus = NavStatus.NONE
    dock_message: str = ""
    dock_target: tuple[float, float, float] | None = None
    dock_fail: bool = False
    docks: list[tuple[float, float, float]] = field(default_factory=list)
    undocks: int = 0

    def dock(self, x: float, y: float, yaw: float) -> tuple[bool, str]:
        self.docks.append((x, y, yaw))
        self.dock_target, self.dock_status = (x, y, yaw), NavStatus.ACTIVE
        return True, "docking"

    def undock(self) -> tuple[bool, str]:
        self.undocks += 1
        x, y, th = self.pose
        self.dock_target = (x - 0.7 * math.cos(th), y - 0.7 * math.sin(th), th)  # back out to the staging pose
        self.dock_status = NavStatus.ACTIVE
        return True, "undocking"

    def cancel_docking(self) -> None:
        if self.dock_status is NavStatus.ACTIVE:
            self.dock_status = NavStatus.CANCELLED

    def follow_path(self, poses: list[PathPose], heading: bool = True) -> tuple[bool, str]:
        self.headings.append(heading)
        self.paths.append(poses)
        self.path, self.target = poses, 1
        self.nav = NavStatus.ACTIVE
        return True, "ok"

    def cancel_navigation(self) -> None:
        self.cancels += 1
        if self.nav is NavStatus.ACTIVE:
            self.nav = NavStatus.CANCELLED
        self.path = []

    def set_speed_limit(self, speed_m_s: float) -> None:
        self.speed = speed_m_s
        self.speeds.append(speed_m_s)

    def step(self, dt: float) -> None:
        if self.dock_status is NavStatus.ACTIVE and self.dock_target is not None:
            if self.dock_fail:
                self.dock_status, self.dock_message = NavStatus.FAILED, "dock marker not detected"
            else:
                self.pose, self.dock_status = self.dock_target, NavStatus.SUCCEEDED
            return
        if self.nav is not NavStatus.ACTIVE or not self.path:
            return
        if self.fail_next:
            self.nav, self.nav_message, self.fail_next = NavStatus.FAILED, "blocked", False
            return
        budget = self.speed * dt
        x, y, th = self.pose
        while budget > 0 and self.target < len(self.path):
            tx, ty, tth = self.path[self.target]
            d = math.hypot(tx - x, ty - y)
            if d <= budget:
                x, y, th = tx, ty, tth
                budget -= d
                self.target += 1
            else:
                x, y = x + (tx - x) * budget / d, y + (ty - y) * budget / d
                budget = 0
        self.pose = (x, y, th)
        if self.target >= len(self.path):
            self.nav = NavStatus.SUCCEEDED


def graph(nodes: list[tuple[str, float, float, str]], lanes: list[dict[str, Any]], **kw: Any) -> RouteGraph:
    return RouteGraph.model_validate({
        "graph_id": "g", "version": 1, "map_id": "m",
        "nodes": [{"id": i, "x": x, "y": y, "type": t, **({"heading": 0.0} if t == "dock" else {})}
                  for i, x, y, t in nodes],
        "lanes": [{"width_m": 1.2, "speed_limit": 0.5, **lane} for lane in lanes],
        **kw,
    })


@pytest.fixture
def plus() -> RouteGraph:
    """A plus-shaped hall: W(0,0) - X(5,0) - E(10,0), S(5,-5) - X - N(5,5); intersection zone Z on the 4 lanes
    at X; charger C(0,5) joined to W; dock D(10,5) entered from E."""
    return graph(
        [("W", 0, 0, "station"), ("X", 5, 0, "waypoint"), ("E", 10, 0, "station"), ("S", 5, -5, "waypoint"),
         ("N", 5, 5, "station"), ("C", 0, 5, "charger"), ("D", 10, 5, "dock")],
        [{"id": "L1", "from": "W", "to": "X", "lock_zone_id": "Z"},
         {"id": "L2", "from": "X", "to": "E", "lock_zone_id": "Z", "speed_limit": 0.3},
         {"id": "L3", "from": "S", "to": "X", "lock_zone_id": "Z"},
         {"id": "L4", "from": "X", "to": "N", "lock_zone_id": "Z"},
         {"id": "L5", "from": "W", "to": "C"},
         {"id": "L6", "from": "E", "to": "D", "direction": "one_way"},
         {"id": "L7", "from": "N", "to": "C", "width_m": 3.6, "passing_allowed": True}],
    )


@dataclass
class World:
    robot: SimRobot
    ctx: Context
    events: list[str]
    loaded: list[bool]

    def run(self, node_tick: Any, seconds: float, dt: float = 0.05) -> Any:
        """Tick `node_tick(ctx)` and the robot until it returns non-running, or time runs out."""
        result = None
        t = 0.0
        while t < seconds:
            self.ctx.now += dt
            self.sync()
            self.ctx.alarms = set()
            result = node_tick(self.ctx)
            if getattr(result, "value", "") in ("success", "failure"):
                return result
            self.robot.step(dt)
            t += dt
        return result

    def sync(self) -> None:
        r = self.robot
        self.ctx.state = RobotSnapshot(pose=r.pose, battery_pct=r.battery_pct, charging=r.charging, nav=r.nav,
                                       nav_message=r.nav_message, dock=r.dock_status, dock_message=r.dock_message)


def make_world(g: RouteGraph, pose: tuple[float, float, float], traffic: TrafficPort | None = None,
               params: RouteParams | None = None) -> World:
    robot = SimRobot(pose=pose)
    events: list[str] = []
    loaded: list[bool] = []
    p = params or RouteParams()
    ctx = Context(now=1000.0, robot=robot, state=RobotSnapshot(pose=pose), traffic=traffic or SoloTraffic(),
                  planner=RoutePlanner(g, p), params=p, board=Board(), max_speed_m_s=0.5, emit=events.append,
                  set_loaded=loaded.append)
    ctx.set_docked = lambda node: setattr(ctx, "docked", node)
    w = World(robot, ctx, events, loaded)
    w.sync()
    return w
