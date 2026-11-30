"""A ROS-free multi-AGV world: real agent cores (agv_agent + agv_route + agv_traffic) on kinematic swerve AGVs.

Each AGV runs the same `AgentCore` as on the Pi, with a `FakeRobot` whose controller is simulated here:
- follows the last path it was sent at the speed limit the agent set, accelerating and braking at `accel_m_s2`,
  and braking to a stop at the path end;
- an optional per-AGV speed cap (a slow AGV) and a breakdown (motors dead: speed 0, the agent keeps running);
- a protective safety field (LiDAR / sonar stop, the last line of defence): an AGV or a person within
  `safety_stop_m` ahead stops the AGV. Traffic rules should keep AGVs out of each other's field; every trip of the
  field is counted.

Peer messages are delivered all-to-all every tick (optionally with loss). People are scripted obstacles that the
front camera of an AGV detects (DetectionsMsg + LiDAR range), so the AGV's detection rules act on them.

There is no PC in this world unless a scenario turns one on (`set_pc`): the AGVs run missions from their own storage
(the acceptance case "PC killed"). The PC only sends heartbeats (with its backend instance id) and commands.

Failure injection (P4.1):
- `net_down`: the AGV's Wi-Fi is gone: no peer messages in or out, no PC heartbeats or commands.
- `reboot(aid, down_s)` / `hang(aid)`: the Pi stops (agent, Nav2, peer messages). The Mega misses the Pi heartbeat,
  opens the contactor after `mega_heartbeat_timeout_s` and latches HEARTBEAT-LOST until a fault clear. After a reboot
  a new `AgentCore` starts from the same config store at the pose where the AGV stopped; a hung agent never returns
  (a stale peer that still stands where it stopped).
- `usb_connected = False`: the Arduino link drops (the base driver reports the link down); the Mega misses the
  heartbeat as above.
"""

from __future__ import annotations

import math
import random
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agv_traffic.messages import LockGrant, LockRelease, LockRequest, Outgoing, PeerState
from fleet_api.faults import encode_fault_codes
from fleet_api.formats import DetectionRules, MissionProgram, RouteGraph
from fleet_api.limits import DEFAULT_MAX_ACCEL_M_S2
from fleet_api.models import (
    AgvState,
    CommandName,
    CommandRequest,
    ConfigKind,
    ConfigOp,
    ConfigRequest,
    Detection,
    DetectionsMsg,
    EventMsg,
    Role,
)

from agv_agent.config_store import ConfigStore
from agv_agent.core import AgentCore, AgentParams
from agv_agent.robot import HOMED, FakeRobot, NavResult, RobotView

IMAGE_W, IMAGE_H = 1280, 720


@dataclass(frozen=True)
class WorldParams:
    dt_s: float = 0.05  # agent cycle (20 Hz)
    accel_m_s2: float = DEFAULT_MAX_ACCEL_M_S2  # controller acceleration and braking
    footprint_radius_m: float = 0.45  # same as agv_traffic (TODO(hardware) there)
    safety_stop_m: float = 0.5  # protective field: obstacle closer than this (gap) ahead of the footprint
    safety_side_m: float = 0.05  # field margin beside the footprint (rectangular field along the travel direction)
    person_radius_m: float = 0.3
    camera_range_m: float = 10.0
    camera_hfov_rad: float = math.radians(60.0)  # same default as AgentParams.camera_hfov_rad
    message_loss: float = 0.0  # probability that one peer message to one AGV is lost
    seed: int = 1
    mega_heartbeat_timeout_s: float = 0.2  # Arduino watchdog: no Pi heartbeat this long -> contactor open (rule 2)
    pc_heartbeat_s: float = 1.0  # PC heartbeat period while the PC is on

    def __post_init__(self) -> None:
        if not (self.dt_s > 0 and self.accel_m_s2 > 0 and self.footprint_radius_m > 0 and self.safety_stop_m > 0):
            raise ValueError("dt_s, accel_m_s2, footprint_radius_m and safety_stop_m must be > 0")
        if not 0.0 <= self.message_loss < 1.0:
            raise ValueError("message_loss must be in [0, 1)")
        if not (self.mega_heartbeat_timeout_s > 0 and self.pc_heartbeat_s > 0):
            raise ValueError("mega_heartbeat_timeout_s and pc_heartbeat_s must be > 0")


@dataclass
class Person:
    x: float
    y: float
    appear_s: float  # world time it steps in
    leave_s: float = math.inf

    def present(self, t: float) -> bool:
        return self.appear_s <= t < self.leave_s


def healthy_view(pose: tuple[float, float, float]) -> RobotView:
    return RobotView(base_age_s=0.05, base_link_ready=True, contactor_closed=True, homing_state=(HOMED, HOMED),
                     scan_age_s=0.1,
                     odom_age_s=0.02, imu_age_s=0.02, nav_ready=True, pose_ok=True, localization_score=0.9,
                     battery_pct=80.0, battery_v=15.8, camera_ok={"front": True, "rear": True},
                     detector_backend={"front": "mock", "rear": "mock"}, vision_age_s=0.5, pose=pose)


@dataclass
class SimAgv:
    agv_id: int
    core: AgentCore
    robot: FakeRobot
    speed_cap_m_s: float = math.inf  # a slow AGV (its own controller never goes faster)
    broken: bool = False  # breakdown: the motors do not move any more
    speed: float = 0.0
    heading: float = 0.0  # direction of travel (map frame)
    _path: list[tuple[float, float, float]] | None = None
    _target: int = 0
    safety_stops: int = 0
    _in_safety: bool = False
    events: list[str] = field(default_factory=list)
    log: list[tuple[float, str]] = field(default_factory=list)  # (world time, event) for timing checks
    distance_m: float = 0.0
    net_down: bool = False  # Wi-Fi lost: no peer messages in or out, no PC
    agent_down: bool = False  # Pi rebooting or agent hung: no agent cycle, no messages, no Pi heartbeat to the Mega
    usb_connected: bool = True  # Pi <-> Arduino serial link
    restart_at: float = math.inf  # world time a rebooting Pi starts its agent again
    _hb_missing_s: float = 0.0

    @property
    def online(self) -> bool:
        """Its agent runs and its network is up (it talks to peers and the PC)."""
        return not self.agent_down and not self.net_down

    @property
    def pose(self) -> tuple[float, float, float]:
        return self.robot.view.pose

    @property
    def xy(self) -> tuple[float, float]:
        return self.robot.view.pose[0], self.robot.view.pose[1]

    def cmd(self, command: CommandName, now: float, **params: object) -> tuple[bool, str]:
        reply = self.core.handle_command(CommandRequest(command=command, params=params, user="scenario",
                                                        role=Role.ENGINEER), now)
        return reply.ok, reply.message

    def put(self, kind: ConfigKind, doc: dict[str, Any], now: float) -> None:
        reply = self.core.handle_config(ConfigRequest(op=ConfigOp.PUT, kind=kind, body=doc, user="scenario",
                                                      role=Role.ENGINEER), now)
        if not reply.ok:
            raise ValueError(f"AGV-{self.agv_id:02d} refused {kind}: {reply.message}")


@dataclass
class Metrics:
    min_gap_m: float = math.inf  # smallest distance between two footprints (centre distance - 2 r)
    collisions: int = 0  # ticks with two footprints overlapping (or an AGV over a person)
    zone_conflicts: int = 0  # ticks with two AGVs inside the same lock zone
    person_min_gap_m: float = math.inf


class World:
    def __init__(self, graph: RouteGraph, params: WorldParams | None = None, workdir: Path | None = None,
                 rules: DetectionRules | None = None) -> None:
        self.p = params or WorldParams()
        self.graph = graph
        self.rules = rules
        self.t = 1000.0
        self.t0 = self.t
        self.agvs: dict[int, SimAgv] = {}
        self.people: list[Person] = []
        self.metrics = Metrics()
        self._rng = random.Random(self.p.seed)
        self._tmp: tempfile.TemporaryDirectory[str] | None = None
        if workdir is None:
            self._tmp = tempfile.TemporaryDirectory(prefix="fcs_scenario_")
            workdir = Path(self._tmp.name)
        self.workdir = workdir
        self._roster: tuple[int, ...] = ()
        self.pc_on = False
        self.pc_instance = ""
        self._pc_next_hb = 0.0

    # ---------------------------------------------------------------- setup
    def add(self, agv_id: int, node_or_pose: str | tuple[float, float, float], speed_cap_m_s: float = math.inf,
            roster: tuple[int, ...] = ()) -> SimAgv:
        """Add an AGV at a node (heading along its first lane) or a pose. `roster` = the site roster (all AGVs)."""
        if isinstance(node_or_pose, str):
            n = self.graph.node(node_or_pose)
            if n is None:
                raise ValueError(f"unknown node {node_or_pose}")
            pose = (n.x, n.y, 0.0)
        else:
            pose = node_or_pose
        robot = FakeRobot(view=healthy_view(pose))
        self._roster = roster
        core = self._new_core(agv_id, robot)
        agv = SimAgv(agv_id, core, robot, speed_cap_m_s=speed_cap_m_s, heading=pose[2])
        core.tick(self.t, robot.view)
        agv.put(ConfigKind.ROUTE_GRAPH, self.graph.to_doc(), self.t)
        if self.rules is not None:
            agv.put(ConfigKind.DETECTION_RULES, self.rules.to_doc(), self.t)
        self.agvs[agv_id] = agv
        return agv

    def _new_core(self, agv_id: int, robot: FakeRobot) -> AgentCore:
        return AgentCore(agv_id, robot, ConfigStore(self.workdir / f"agv_{agv_id:02d}"), self.t,
                         params=AgentParams(roster=self._roster, camera_hfov_rad=self.p.camera_hfov_rad))

    def fleet(self, starts: dict[int, str | tuple[float, float, float]], **caps: float) -> list[SimAgv]:
        """Add all AGVs with the same site roster, then let them hear each other for 2 s."""
        roster = tuple(sorted(starts))
        out = [self.add(aid, where, speed_cap_m_s=caps.get(f"cap_{aid}", math.inf), roster=roster)
               for aid, where in starts.items()]
        self.run(2.0)
        for a in out:
            if a.core.state is not AgvState.IDLE:
                raise RuntimeError(f"AGV-{a.agv_id:02d} is {a.core.state} after start-up, expected IDLE")
        return out

    def goto(self, agv_id: int, node: str) -> None:
        ok, msg = self.agvs[agv_id].cmd(CommandName.GOTO_NODE, self.t, node_id=node)
        if not ok:
            raise RuntimeError(f"AGV-{agv_id:02d} goto {node}: {msg}")

    def start_mission(self, agv_id: int, program: MissionProgram) -> None:
        agv = self.agvs[agv_id]
        agv.put(ConfigKind.MISSION, program.to_doc(), self.t)
        ok, msg = agv.cmd(CommandName.START_MISSION, self.t, mission_id=program.mission_id)
        if not ok:
            raise RuntimeError(f"AGV-{agv_id:02d} mission {program.mission_id}: {msg}")

    # ---------------------------------------------------------------- failure injection
    def reboot(self, agv_id: int, down_s: float) -> None:
        """The Pi reboots now: everything on it stops; a new agent starts `down_s` later (no OFFLINE message)."""
        a = self.agvs[agv_id]
        a.agent_down, a.restart_at = True, self.t + down_s
        a.log.append((self.t, "Pi reboot"))

    def hang(self, agv_id: int) -> None:
        """The agent hangs for good: a stale peer (it stops where it is, the Mega watchdog opens the contactor)."""
        a = self.agvs[agv_id]
        a.agent_down, a.restart_at = True, math.inf
        a.log.append((self.t, "agent hung"))

    def set_pc(self, on: bool, instance: str = "") -> None:
        """PC (backend) on with a new instance id, or killed."""
        self.pc_on, self._pc_next_hb = on, self.t
        if on:
            self.pc_instance = instance or f"pc-{self.t:.0f}"

    def pc_reaches(self, agv_id: int) -> bool:
        return self.pc_on and self.agvs[agv_id].online

    def _restart(self, a: SimAgv) -> None:
        v = a.robot.view
        v.nav_result, v.dock_result = NavResult.NONE, NavResult.NONE  # Nav2 restarted with the Pi
        a.robot.paths.clear()
        a._path = None
        a.core = self._new_core(a.agv_id, a.robot)
        a.agent_down, a.restart_at = False, math.inf
        a.log.append((self.t, "agent restarted"))

    def _mega(self, a: SimAgv, dt: float) -> None:
        """Arduino: Pi heartbeat watchdog (rule 2), contactor, serial link state seen by the base driver."""
        v = a.robot.view
        v.base_link_ready = a.usb_connected
        v.base_link_fault = "" if a.usb_connected else "serial port lost"
        a._hb_missing_s = a._hb_missing_s + dt if (a.agent_down or not a.usb_connected) else 0.0
        if a._hb_missing_s > self.p.mega_heartbeat_timeout_s:
            v.fault_bits |= encode_fault_codes(["HEARTBEAT-LOST"])  # latched until FAULT_CLEAR
        if v.fault_bits or v.estop_inputs:
            v.contactor_closed = False
        if a.agent_down and v.nav_result is NavResult.ACTIVE:
            v.nav_result = NavResult.NONE  # Nav2 runs on the Pi: gone with it

    # ---------------------------------------------------------------- run
    @property
    def elapsed_s(self) -> float:
        return self.t - self.t0

    def run(self, seconds: float, until: Any = None, each: Any = None) -> bool:
        """Advance; call `each(world)` after every step; stop early once `until(world)` is true (returns True then)."""
        steps = max(1, round(seconds / self.p.dt_s))
        for _ in range(steps):
            self.step()
            if each is not None:
                each(self)
            if until is not None and until(self):
                return True
        return False

    def step(self) -> None:
        dt = self.p.dt_s
        self.t += dt
        for a in self.agvs.values():
            if a.agent_down and self.t >= a.restart_at:
                self._restart(a)
            self._mega(a, dt)
            self._perceive(a)
            self._drive(a, dt)
        if self.pc_on and self.t >= self._pc_next_hb:
            self._pc_next_hb = self.t + self.p.pc_heartbeat_s
            for a in self.agvs.values():
                if a.online:
                    a.core.on_pc_heartbeat(self.pc_instance, self.t)
        for a in self.agvs.values():
            if a.agent_down:
                continue
            a.core.tick(self.t, a.robot.view)
            new = [m.message for m in a.core.drain_outbox() if isinstance(m, EventMsg)]
            a.events.extend(new)
            a.log.extend((self.t, e) for e in new)
        outs = {aid: a.core.traffic_out() for aid, a in self.agvs.items() if not a.agent_down}
        for src, msgs in outs.items():
            if self.agvs[src].net_down:
                continue
            for dst, b in self.agvs.items():
                if dst != src and b.online:
                    self._deliver(b, msgs)
        self._measure()

    def _deliver(self, agv: SimAgv, msgs: list[Outgoing]) -> None:
        pt = agv.core.peer_traffic
        if pt is None:
            return
        for m in msgs:
            if self.p.message_loss and self._rng.random() < self.p.message_loss:
                continue
            if isinstance(m, PeerState):
                pt.on_peer_state(m, self.t)
            elif isinstance(m, LockRequest):
                pt.on_request(m, self.t)
            elif isinstance(m, LockGrant):
                pt.on_grant(m, self.t)
            elif isinstance(m, LockRelease):
                pt.on_release(m, self.t)

    # ---------------------------------------------------------------- perception (front camera + LiDAR range)
    def _perceive(self, a: SimAgv) -> None:
        if a.agent_down:
            return
        x, y, th = a.pose
        dets: list[Detection] = []
        scan: list[tuple[float, float]] = []
        half = self.p.camera_hfov_rad / 2
        f_px = (IMAGE_W / 2) / math.tan(half)
        for person in self.people:
            if not person.present(self.t):
                continue
            dx, dy = person.x - x, person.y - y
            rng = math.hypot(dx, dy)
            bearing = math.atan2(dy, dx) - th
            bearing = math.atan2(math.sin(bearing), math.cos(bearing))
            if rng > self.p.camera_range_m or abs(bearing) >= half:
                continue
            cx = IMAGE_W / 2 - f_px * math.tan(bearing)
            dets.append(Detection(class_name="person", score=0.9, x=cx - 50, y=200, w=100, h=300))
            scan.append((bearing, max(0.0, rng - self.p.person_radius_m)))
        if dets:
            a.robot.view.person_age_s = 0.0
            a.core.set_perception({"front": DetectionsMsg(agv_id=a.agv_id, camera="front", image_width=IMAGE_W,
                                                          image_height=IMAGE_H, detections=dets)}, scan, self.t)
        else:
            a.robot.view.person_age_s += self.p.dt_s

    # ---------------------------------------------------------------- controller + kinematics
    def _obstacle_ahead(self, a: SimAgv, heading: float) -> bool:
        x, y = a.xy
        r = self.p.footprint_radius_m
        bodies = [(b.xy, r) for b in self.agvs.values() if b is not a]
        bodies += [((pp.x, pp.y), self.p.person_radius_m) for pp in self.people if pp.present(self.t)]
        c, s = math.cos(heading), math.sin(heading)
        for (bx, by), br in bodies:
            dx, dy = bx - x, by - y
            along, across = dx * c + dy * s, -dx * s + dy * c
            # rectangular field: as wide as the footprint plus the field margin, `safety_stop_m` ahead of it
            if along > 0 and along - r - br <= self.p.safety_stop_m and abs(across) < r + br + self.p.safety_side_m:
                return True
        return False

    def _drive(self, a: SimAgv, dt: float) -> None:
        v = a.robot.view
        path = a.robot.paths[-1] if a.robot.paths else None
        active = v.nav_result is NavResult.ACTIVE and path
        if active and path is not None and path is not a._path:
            a._path = new = path
            x, y = a.xy
            a._target = min(range(len(new)), key=lambda i: math.hypot(new[i][0] - x, new[i][1] - y))
        remaining = 0.0
        heading = a.heading
        if active and a._path:
            x, y = a.xy
            pts = a._path[a._target:]
            px, py = x, y
            for qx, qy, _ in pts:
                remaining += math.hypot(qx - px, qy - py)
                px, py = qx, qy
            for qx, qy, _ in pts:
                if math.hypot(qx - x, qy - y) > 1e-6:
                    heading = math.atan2(qy - y, qx - x)
                    break
        target = 0.0
        teleop = a.robot.teleop
        manual = not active and a.core.state is AgvState.MANUAL and not a.agent_down and any(teleop)
        if manual:
            heading = v.pose[2] + math.atan2(teleop[1], teleop[0])
        if active and not a.broken:
            target = min(a.robot.speed_limit, a.speed_cap_m_s, math.sqrt(2 * self.p.accel_m_s2 * remaining))
        elif manual and not a.broken:
            target = min(math.hypot(teleop[0], teleop[1]), a.speed_cap_m_s)
        if not v.contactor_closed:
            target, a.speed = 0.0, 0.0  # motor power cut (contactor open)
        tripped = (a.speed > 0.0 or target > 0.0) and self._obstacle_ahead(a, heading)
        if tripped:
            target = 0.0
            a.speed = 0.0  # protective stop
            if not a._in_safety:
                a.safety_stops += 1
        a._in_safety = tripped
        if a.broken:
            a.speed = 0.0
        step = self.p.accel_m_s2 * dt
        a.speed = min(target, a.speed + step) if target >= a.speed else max(target, a.speed - step)
        budget = a.speed * dt
        x, y, th = v.pose
        if active and a._path:
            while budget > 1e-12 and a._target < len(a._path):
                tx, ty, _ = a._path[a._target]
                d = math.hypot(tx - x, ty - y)
                if d <= budget:
                    x, y = tx, ty
                    budget -= d
                    a._target += 1
                else:
                    x, y = x + (tx - x) * budget / d, y + (ty - y) * budget / d
                    budget = 0.0
            if a._target >= len(a._path):
                a.speed = 0.0
                th = a._path[-1][2]
                v.nav_result = NavResult.SUCCEEDED
            else:
                th = heading
        elif a.speed > 0:  # manual drive, or navigation cancelled: brake straight on
            x, y = x + math.cos(heading) * budget, y + math.sin(heading) * budget
        a.distance_m += math.hypot(x - v.pose[0], y - v.pose[1])
        a.heading = heading
        v.pose = (x, y, th)
        bx = a.speed * math.cos(heading - th)
        by = a.speed * math.sin(heading - th)
        v.velocity = (bx, by, 0.0)

    # ---------------------------------------------------------------- safety metrics
    def _measure(self) -> None:
        r = self.p.footprint_radius_m
        agvs = list(self.agvs.values())
        for i, a in enumerate(agvs):
            for b in agvs[i + 1:]:
                gap = math.hypot(a.xy[0] - b.xy[0], a.xy[1] - b.xy[1]) - 2 * r
                self.metrics.min_gap_m = min(self.metrics.min_gap_m, gap)
                if gap < 0:
                    self.metrics.collisions += 1
            for pp in self.people:
                if pp.present(self.t):
                    gap = math.hypot(a.xy[0] - pp.x, a.xy[1] - pp.y) - r - self.p.person_radius_m
                    self.metrics.person_min_gap_m = min(self.metrics.person_min_gap_m, gap)
                    if gap < 0:
                        self.metrics.collisions += 1
        for zone in {ln.lock_zone_id for ln in self.graph.lanes if ln.lock_zone_id}:
            inside = [a for a in agvs if self._in_zone(zone, a)]
            if len(inside) > 1:
                self.metrics.zone_conflicts += 1

    def _in_zone(self, zone: str, a: SimAgv) -> bool:
        pt = a.core.peer_traffic
        return pt is not None and pt.geo.in_zone(zone, a.xy[0], a.xy[1], self.p.footprint_radius_m)

    def close(self) -> None:
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None
