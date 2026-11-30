"""A small behaviour tree and the route nodes.

Control nodes: `Sequence` (with memory), `Fallback`. Route nodes (MASTER_PROMPT P3.2): `FollowRoute`,
`GoToStation`, `Dock`, `ChargeUntil`, `AcquireZone`, `ReleaseZone`, `FollowPeer`, `Overtake`, `Reroute`, plus
`PlanRoute`, `WaitSeconds`, `WaitForSignal`, `SetLoaded`, and for chargers (P3.4) `ClaimCharger`, `DriveToClaim`,
`DockRobot`, `Undock`, `ChargeAt`. Nodes are ticked at the agent rate (20 Hz) and never
block. `halt` stops whatever a node started (navigation goal), `reset` makes it start over on its next tick.
"""

from __future__ import annotations

import enum
import math
from collections.abc import Sequence as Seq

from fleet_api.formats import NodeType

from .context import Context, NavStatus
from .path import build_path, distance_to_lanes, distance_to_leg_start, progress_on, remaining_m
from .planner import Leg

SPEED_EPS_M_S = 1e-3


class Status(enum.Enum):
    SUCCESS = "success"
    FAILURE = "failure"
    RUNNING = "running"


class Node:
    name = "node"

    def tick(self, ctx: Context) -> Status:
        raise NotImplementedError

    def halt(self, ctx: Context) -> None:
        """Stop actions this node started (it may be ticked again later)."""
        return None

    def reset(self) -> None:
        """Forget progress: the next tick starts over."""
        return None


# ---------------------------------------------------------------- control nodes


class Sequence(Node):
    """Children in order; RUNNING/FAILURE stop the sequence. Remembers the running child."""

    name = "Sequence"

    def __init__(self, children: Seq[Node]) -> None:
        self.children = list(children)
        self.index = 0

    def tick(self, ctx: Context) -> Status:
        while self.index < len(self.children):
            st = self.children[self.index].tick(ctx)
            if st is not Status.SUCCESS:
                return st
            self.index += 1
        return Status.SUCCESS

    def halt(self, ctx: Context) -> None:
        if self.index < len(self.children):
            self.children[self.index].halt(ctx)

    def reset(self) -> None:
        self.index = 0
        for c in self.children:
            c.reset()


class Fallback(Node):
    """Children in order until one does not fail."""

    name = "Fallback"

    def __init__(self, children: Seq[Node]) -> None:
        self.children = list(children)
        self.index = 0

    def tick(self, ctx: Context) -> Status:
        while self.index < len(self.children):
            st = self.children[self.index].tick(ctx)
            if st is not Status.FAILURE:
                return st
            self.index += 1
        return Status.FAILURE

    def halt(self, ctx: Context) -> None:
        if self.index < len(self.children):
            self.children[self.index].halt(ctx)

    def reset(self) -> None:
        self.index = 0
        for c in self.children:
            c.reset()


# ---------------------------------------------------------------- zones


def zone_lanes(ctx: Context, zone: str) -> list[tuple[tuple[float, float, float, float], float]]:
    """The zone's area: (segment, half width) of every lane carrying its id."""
    nodes = ctx.planner.nodes
    return [((nodes[lane.from_node].x, nodes[lane.from_node].y, nodes[lane.to_node].x, nodes[lane.to_node].y),
             lane.width_m / 2)
            for lane in ctx.planner.graph.lanes
            if lane.lock_zone_id == zone and lane.from_node in nodes and lane.to_node in nodes]


def footprint_gap(ctx: Context, zones: Seq[str], x: float, y: float) -> float:
    """Space between the AGV's footprint at (x, y) and the nearest lane corridor of the zones (< 0 = inside)."""
    gaps = [distance_to_lanes(x, y, [seg]) - half - ctx.params.footprint_radius_m
            for z in zones for seg, half in zone_lanes(ctx, z)]
    return min(gaps, default=math.inf)


def zone_clear(ctx: Context, zone: str) -> bool:
    """The AGV's footprint is fully out of the zone's lane corridors (+ release margin)."""
    x, y, _ = ctx.state.pose
    return footprint_gap(ctx, [zone], x, y) > ctx.params.lock_release_margin_m


def release_clear_zones(ctx: Context, keep: frozenset[str]) -> None:
    """Release every held zone the AGV has left and no longer needs (also used when no route is active)."""
    for zone in sorted(ctx.traffic.held() - keep):
        if ":" in zone:
            continue  # reservations (dock:<node>, pass:<lane>) are not areas: their owners release them
        if zone_clear(ctx, zone):
            ReleaseZone(zone).tick(ctx)


class AcquireZone(Node):
    """Request a chain of lock zones; SUCCESS once all are held (safety rule 7: never enter before)."""

    name = "AcquireZone"

    def __init__(self, zones: Seq[str]) -> None:
        self.zones = tuple(zones)

    def tick(self, ctx: Context) -> Status:
        if ctx.traffic.request(self.zones, ctx.now):
            return Status.SUCCESS
        reason = ctx.traffic.wait_reason(self.zones)
        ctx.board.waiting = f"zone {', '.join(self.zones)}" + (f": {reason}" if reason else "")
        return Status.RUNNING


class ReleaseZone(Node):
    name = "ReleaseZone"

    def __init__(self, zone: str) -> None:
        self.zone = zone

    def tick(self, ctx: Context) -> Status:
        if self.zone in ctx.traffic.held():
            ctx.traffic.release(self.zone, ctx.now)
            ctx.emit(f"released zone {self.zone}")
        return Status.SUCCESS


# ---------------------------------------------------------------- traffic helpers ticked by FollowRoute


class FollowPeer(Node):
    """Speed limit from a leader ahead (docs/traffic_protocol.md section 3); only ever lowers the speed."""

    name = "FollowPeer"

    def tick(self, ctx: Context) -> Status:
        b = ctx.board
        b.follow_limit_m_s = ctx.traffic.follow_limit_m_s(b.lane_id, b.s_m, b.next_lane_id, ctx.now)
        return Status.SUCCESS


class Overtake(Node):
    """Shift the path sideways while the traffic manager runs an overtake on a lane that allows it (section 4).
    The overtake decision and phases belong to agv_traffic; this node only applies the granted offset."""

    name = "Overtake"

    def tick(self, ctx: Context) -> Status:
        b, p = ctx.board, ctx.params
        route = b.route
        b.offsets = {}
        if route is None or b.leg_index >= len(route.legs):
            return Status.SUCCESS
        leg = route.legs[b.leg_index]
        if not leg.lane_id or not leg.passing_allowed or leg.width_m < p.overtake_min_width_m:
            return Status.SUCCESS
        max_off = leg.width_m / 2 - p.overtake_side_margin_m - p.footprint_radius_m
        if max_off <= 0:
            return Status.SUCCESS
        off = ctx.traffic.overtake_offset_m(leg.lane_id, max_off, ctx.now)
        if off is not None:
            b.offsets = {b.leg_index: max(-max_off, min(max_off, off))}
        return Status.SUCCESS


# ---------------------------------------------------------------- route following


class PlanRoute(Node):
    name = "PlanRoute"

    def __init__(self, target: str) -> None:
        self.target = target

    def tick(self, ctx: Context) -> Status:
        x, y, _ = ctx.state.pose
        blocked = ctx.board.blocked(ctx.now)
        toward = {lane: node for lane, node in ctx.board.blocked_toward.items() if lane in blocked}
        route = ctx.planner.plan(x, y, self.target, blocked, toward)
        if isinstance(route, str):
            ctx.board.failure = route
            ctx.board.failed_lane = ""
            return Status.FAILURE
        ctx.board.route = route
        return Status.SUCCESS


class FollowRoute(Node):
    """Drive the planned route lane by lane with the controller (Nav2 FollowPath).

    Each tick: track progress, release zones left behind, request the zone chain ahead when within
    `lock_request_distance_m`, extend the path up to the next zone that is not held (stop line
    `lock_stop_distance_m` before it), apply the lane speed (lowered by FollowPeer and the last-lane speed), and
    fail on a navigation failure or a lane blocked by a stopped leader (Reroute takes over)."""

    name = "FollowRoute"

    def __init__(self, final_speed_m_s: float | None = None, end_cut_m: float = 0.0) -> None:
        self.final_speed_m_s = final_speed_m_s
        self.end_cut_m = end_cut_m  # stop this far before the goal node (dock staging pose)
        self.follow = FollowPeer()
        self.overtake = Overtake()
        self.reset()

    def reset(self) -> None:
        self.leg = 0
        self.s = 0.0
        self.sent_key: tuple[int, float, tuple[tuple[int, float], ...]] | None = None
        self.goal_active = False
        self.speed_sent = -1.0
        self.wait_logged = ""
        self.wait_logged_at = -math.inf

    def halt(self, ctx: Context) -> None:
        if self.goal_active:
            ctx.robot.cancel_navigation()
        self.goal_active = False
        self.sent_key = None
        ctx.board.route_zones = frozenset()
        ctx.board.path = []

    @staticmethod
    def _chain(legs: Seq[Leg], k: int) -> list[str]:
        zones: list[str] = []
        while k < len(legs) and legs[k].lock_zone_id:
            z = legs[k].lock_zone_id
            assert z is not None
            if z not in zones:
                zones.append(z)
            k += 1
        return zones

    def _horizon(self, ctx: Context, legs: Seq[Leg]) -> tuple[int, float, str]:
        """(last leg the AGV may drive, metres cut from its end, what it waits for)."""
        p = ctx.params
        k = self.leg
        while k < len(legs):
            z = legs[k].lock_zone_id
            if z and z not in ctx.traffic.held():
                chain = self._chain(legs, k)
                dist = distance_to_leg_start(legs, self.leg, self.s, k)
                if dist <= p.lock_request_distance_m and AcquireZone(chain).tick(ctx) is Status.SUCCESS:
                    ctx.emit(f"zone {', '.join(chain)} granted")
                    k += 1  # now held: look further
                    continue
                waiting = ctx.board.waiting if dist <= p.lock_request_distance_m else ""
                stop = self._stop_line(ctx, legs, k, chain)
                if stop is None:
                    return self.leg - 1, 0.0, waiting  # already at the stop line: hold here
                return stop[0], stop[1], waiting
            k += 1
        return len(legs) - 1, 0.0, ""

    def _stop_line(self, ctx: Context, legs: Seq[Leg], k: int, chain: Seq[str]) -> tuple[int, float] | None:
        """Last point before leg k where the footprint is still `lock_stop_distance_m` clear of every lane corridor
        of the zone chain: (leg, metres cut from its end). Searched back along the route to the AGV; None when the
        AGV is already there (it holds where it stands)."""
        p = ctx.params
        step = p.path_spacing_m / 2
        for j in range(k - 1, self.leg - 1, -1):
            leg = legs[j]
            length = leg.length_m
            if length < 1e-9:
                continue
            s_min = self.s if j == self.leg else 0.0
            s = length
            while s >= s_min - 1e-9:
                x = leg.x0 + (leg.x1 - leg.x0) * s / length
                y = leg.y0 + (leg.y1 - leg.y0) * s / length
                if footprint_gap(ctx, chain, x, y) >= p.lock_stop_distance_m:
                    return j, length - s
                s -= step
        return None

    def tick(self, ctx: Context) -> Status:
        b, p = ctx.board, ctx.params
        route = b.route
        if route is None:
            b.failure = "no route"
            return Status.FAILURE
        legs = route.legs
        if not legs:
            return Status.SUCCESS  # already at the goal node
        x, y, _ = ctx.state.pose
        self.leg, self.s = progress_on(legs, x, y, self.leg)
        leg = legs[self.leg]
        b.leg_index, b.s_m, b.lane_id = self.leg, self.s, leg.lane_id
        b.next_lane_id = legs[self.leg + 1].lane_id if self.leg + 1 < len(legs) else ""
        b.waiting = ""
        if ctx.hold:  # detection rule: stand still until the object is gone, then continue from here
            if self.goal_active:
                ctx.robot.cancel_navigation()
                self.goal_active = False
            self.sent_key = None
            b.path = []
            self._log_wait(ctx, ctx.hold)
            return Status.RUNNING
        self.follow.tick(ctx)
        self.overtake.tick(ctx)

        needed = frozenset(z for lg in legs[self.leg:] if (z := lg.lock_zone_id) and z in ctx.traffic.held())
        release_clear_zones(ctx, keep=needed)

        end, cut, waiting = self._horizon(ctx, legs)
        b.route_zones = frozenset(z for lg in legs[self.leg:] if (z := lg.lock_zone_id) and z in ctx.traffic.held())
        full = end == len(legs) - 1  # no zone left to wait for: drive to the goal (or its staging pose)
        if full:
            cut = max(cut, self.end_cut_m)

        # Blocked behind a stopped leader in a lane without passing -> reroute.
        if leg.lane_id and ctx.traffic.leader_stopped_s(leg.lane_id, ctx.now) >= p.queue_reroute_s and not b.offsets:
            ctx.alarms.add("TRAFFIC-BLOCKED")
            b.failed_lane, b.failure = leg.lane_id, f"lane {leg.lane_id} blocked by a stopped AGV"
            b.failed_toward = leg.to_node  # the stopped AGV is ahead: the lane may still be left backwards
            return Status.FAILURE

        if end < self.leg:  # holding at a zone entrance
            if self.goal_active:
                ctx.robot.cancel_navigation()
                self.goal_active = False
            self.sent_key = None
            b.path = []
            self._log_wait(ctx, waiting)
            return Status.RUNNING

        key = (end, round(cut, 3), tuple(sorted(b.offsets.items())))
        sent_now = False  # the snapshot's navigation status belongs to the previous goal until the next tick
        if key != self.sent_key:
            # A node heading is driven to only at the goal; otherwise the AGV keeps its heading (swerve: no
            # needless turn in place, which Nav2's progress checker would also count as no progress).
            heading = full and route.goal_heading is not None
            final_yaw = route.goal_heading if heading else ctx.state.pose[2]
            poses = build_path(legs, (x, y), self.leg, end, cut, p.path_spacing_m, final_yaw, b.offsets)
            if len(poses) >= 2:
                ok, msg = ctx.robot.follow_path(poses, heading)
                if not ok:
                    b.failed_lane, b.failure = "", f"controller refused the path: {msg}"
                    return Status.FAILURE
                self.goal_active = sent_now = True
                b.path = poses
            elif self.goal_active:  # nothing left to drive before the stop line
                ctx.robot.cancel_navigation()
                self.goal_active = False
                b.path = []
            self.sent_key = key

        self._apply_speed(ctx, legs, max(0.0, remaining_m(legs, self.leg, self.s, end) - cut))

        if sent_now:
            return Status.RUNNING
        if self.goal_active:
            nav = ctx.state.nav
            if nav is NavStatus.SUCCEEDED:
                self.goal_active = False
            elif nav in (NavStatus.FAILED, NavStatus.CANCELLED):
                self.goal_active = False
                b.failed_lane = leg.lane_id
                b.failure = f"navigation {nav.value} on {leg.lane_id or 'the way onto the graph'}" + (
                    f": {ctx.state.nav_message}" if ctx.state.nav_message else "")
                return Status.FAILURE
        if not self.goal_active:
            if full:
                last = legs[-1]
                k = min(1.0, cut / last.length_m) if last.length_m > 1e-9 else 0.0
                gx, gy = last.x1 + (last.x0 - last.x1) * k, last.y1 + (last.y0 - last.y1) * k
                if math.hypot(gx - x, gy - y) <= p.arrive_tolerance_m:
                    b.path = []
                    return Status.SUCCESS
                self.sent_key = None  # controller stopped short: send the rest again
            else:
                self._log_wait(ctx, waiting)
        return Status.RUNNING

    def _apply_speed(self, ctx: Context, legs: Seq[Leg], to_end_m: float) -> None:
        """Lane speed, lowered by a leader (FollowPeer), the dock speed, and an approach profile before the end
        of the path (goal or stop line) so the controller does not run past it. Never above the AGV limit."""
        p = ctx.params
        leg = legs[self.leg]
        speed = min(leg.speed_limit_m_s, ctx.max_speed_m_s)
        if ctx.board.follow_limit_m_s is not None:
            speed = min(speed, max(0.0, ctx.board.follow_limit_m_s))
        if self.final_speed_m_s is not None and self.leg == len(legs) - 1:
            speed = min(speed, self.final_speed_m_s)
        approach = max(p.approach_min_speed_m_s, math.sqrt(2.0 * p.approach_decel_m_s2 * to_end_m))
        speed = min(speed, approach)
        speed = max(p.speed_step_m_s, math.floor(speed / p.speed_step_m_s + 1e-9) * p.speed_step_m_s) \
            if speed >= p.speed_step_m_s else speed
        if abs(speed - self.speed_sent) > SPEED_EPS_M_S:
            ctx.robot.set_speed_limit(speed)
            self.speed_sent = speed

    def _log_wait(self, ctx: Context, waiting: str) -> None:
        ctx.board.waiting = waiting
        if waiting and (waiting != self.wait_logged
                        or ctx.now - self.wait_logged_at >= ctx.params.wait_event_period_s):
            ctx.emit(f"waiting for {waiting}")
            self.wait_logged, self.wait_logged_at = waiting, ctx.now


class Reroute(Node):
    """Decorator: when the child fails because of a lane, avoid that lane for a while and start the child over
    (it re-plans). Gives up after `max_reroutes`. Reversing out of a one-way lane never happens: the planner
    only continues in the lane's direction."""

    name = "Reroute"

    def __init__(self, child: Node) -> None:
        self.child = child
        self.count = 0

    def tick(self, ctx: Context) -> Status:
        st = self.child.tick(ctx)
        if st is not Status.FAILURE:
            return st
        b = ctx.board
        if not b.failed_lane or self.count >= ctx.params.max_reroutes:
            return Status.FAILURE
        self.count += 1
        lane = b.failed_lane
        b.blocked_until[lane] = ctx.now + ctx.params.reroute_block_s
        if b.failed_toward:
            b.blocked_toward[lane] = b.failed_toward
        else:
            b.blocked_toward.pop(lane, None)
        ctx.emit(f"rerouting around lane {lane} ({b.failure}); attempt {self.count}/{ctx.params.max_reroutes}")
        b.failed_lane, b.failed_toward = "", ""
        self.child.halt(ctx)
        self.child.reset()
        return Status.RUNNING

    def halt(self, ctx: Context) -> None:
        self.child.halt(ctx)

    def reset(self) -> None:
        self.count = 0
        self.child.reset()


class SetLoaded(Node):
    name = "SetLoaded"

    def __init__(self, loaded: bool) -> None:
        self.loaded = loaded

    def tick(self, ctx: Context) -> Status:
        ctx.set_loaded(self.loaded)
        return Status.SUCCESS


class GoToStation(Sequence):
    """Plan over the route graph and drive there (zone locks, following, passing, reroute); optionally set the
    payload flag on arrival. Standing docked, the AGV first undocks (and gives the charger free)."""

    name = "GoToStation"

    def __init__(self, target: str, loaded_after: bool | None = None, final_speed_m_s: float | None = None,
                 end_cut_m: float = 0.0) -> None:
        self.target = target
        children: list[Node] = [Undock(), Reroute(Sequence([PlanRoute(target),
                                                            FollowRoute(final_speed_m_s, end_cut_m)]))]
        if loaded_after is not None:
            children.append(SetLoaded(loaded_after))
        super().__init__(children)


# ---------------------------------------------------------------- chargers and docks (P3.4)


def dock_claim(node_id: str) -> str:
    """Lock name that reserves a charger / dock among the AGVs (agv_traffic zone-lock protocol)."""
    return f"dock:{node_id}"


class ClaimCharger(Node):
    """Reserve a charger or dock before driving there, so two AGVs never head for the same one. `target` = a node,
    or "" for the nearest free charger / dock (tries the next one when a claim is not granted within
    `charger_claim_timeout_s`)."""

    name = "ClaimCharger"

    def __init__(self, target: str = "") -> None:
        self.target = target
        self.reset()

    def reset(self) -> None:
        self.index = 0
        self.since = -1.0

    def _candidates(self, ctx: Context) -> list[str]:
        if self.target:
            return [self.target]
        x, y, _ = ctx.state.pose
        chargers = [n for n in ctx.planner.graph.nodes if n.type in (NodeType.CHARGER, NodeType.DOCK)]
        return [n.id for n in sorted(chargers, key=lambda n: math.hypot(n.x - x, n.y - y))]

    def tick(self, ctx: Context) -> Status:
        b = ctx.board
        cands = self._candidates(ctx)
        if not cands:
            b.failure = "the route graph has no charger or dock"
            return Status.FAILURE
        if ctx.docked and ctx.docked in cands:  # already at one: keep it (its claim is still held)
            b.claim = ctx.docked
            ctx.traffic.request((dock_claim(ctx.docked),), ctx.now)
            return Status.SUCCESS
        if self.since < 0:
            self.since = ctx.now
        cand = cands[self.index % len(cands)]
        if ctx.traffic.request((dock_claim(cand),), ctx.now):
            b.claim = cand
            ctx.emit(f"charger {cand} reserved")
            return Status.SUCCESS
        b.waiting = f"charger {cand} ({ctx.traffic.wait_reason((dock_claim(cand),)) or 'in use'})"
        if len(cands) > 1 and ctx.now - self.since >= ctx.params.charger_claim_timeout_s:
            self.index, self.since = self.index + 1, ctx.now  # try the next one (the request is withdrawn)
        return Status.RUNNING


class DockRobot(Node):
    """Final docking from the staging pose on the dock marker (docking server), then the AGV counts as docked."""

    name = "DockRobot"

    def __init__(self, target: str) -> None:
        self.target = target
        self.reset()

    def reset(self) -> None:
        self.started = False

    def tick(self, ctx: Context) -> Status:
        b = ctx.board
        node = ctx.planner.nodes.get(self.target)
        if node is None or node.heading is None:
            b.failure = f"dock {self.target} unknown or without heading"
            return Status.FAILURE
        if ctx.hold:  # detection rule: stop the docking manoeuvre, start it over once clear
            if self.started:
                ctx.robot.cancel_docking()
                self.started = False
            b.waiting = ctx.hold
            return Status.RUNNING
        if not self.started:
            ok, msg = ctx.robot.dock(node.x, node.y, node.heading)
            if not ok:
                b.failure, b.failure_alarm = f"docking at {self.target} refused: {msg}", "DOCK-FAILED"
                return Status.FAILURE
            self.started = True
            ctx.emit(f"docking at {self.target}")
            return Status.RUNNING  # the snapshot still shows the previous action until the next tick
        st = ctx.state.dock
        if st is NavStatus.SUCCEEDED:
            ctx.set_docked(self.target)
            ctx.emit(f"docked at {self.target}")
            return Status.SUCCESS
        if st in (NavStatus.FAILED, NavStatus.CANCELLED):
            b.failure = f"docking at {self.target} {st.value}" + (
                f": {ctx.state.dock_message}" if ctx.state.dock_message else "")
            b.failure_alarm = "DOCK-FAILED"
            return Status.FAILURE
        b.waiting = ""
        return Status.RUNNING

    def halt(self, ctx: Context) -> None:
        if self.started:
            ctx.robot.cancel_docking()
        self.started = False


class Undock(Node):
    """Leave the charger the AGV stands at (docking server undock for docks; chargers need no manoeuvre) and give
    its claim free. Nothing to do when not docked."""

    name = "Undock"

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.started = False

    def tick(self, ctx: Context) -> Status:
        here = ctx.docked
        if not here:
            return Status.SUCCESS
        node = ctx.planner.nodes.get(here)
        if node is not None and node.type is NodeType.DOCK:
            if not self.started:
                ok, msg = ctx.robot.undock()
                if not ok:
                    ctx.board.failure, ctx.board.failure_alarm = f"undocking refused: {msg}", "DOCK-FAILED"
                    return Status.FAILURE
                self.started = True
                ctx.emit(f"undocking from {here}")
                return Status.RUNNING
            st = ctx.state.dock
            if st in (NavStatus.FAILED, NavStatus.CANCELLED):
                ctx.board.failure = f"undocking {st.value}: {ctx.state.dock_message}"
                ctx.board.failure_alarm = "DOCK-FAILED"
                return Status.FAILURE
            if st is not NavStatus.SUCCEEDED:
                return Status.RUNNING
        ctx.set_docked("")
        ctx.traffic.release(dock_claim(here), ctx.now)
        if ctx.board.claim == here:
            ctx.board.claim = ""
        ctx.emit(f"left {here}")
        self.started = False
        return Status.SUCCESS

    def halt(self, ctx: Context) -> None:
        if self.started:
            ctx.robot.cancel_docking()
        self.started = False


class DriveToClaim(Node):
    """Drive to the reserved charger: a dock = route to its staging pose + docking; a charger = route to the node.
    Nothing to do when already docked there."""

    name = "DriveToClaim"

    def __init__(self) -> None:
        self.child: Node | None = None
        self.for_claim = ""

    def reset(self) -> None:
        self.child, self.for_claim = None, ""

    def tick(self, ctx: Context) -> Status:
        claim = ctx.board.claim
        if not claim:
            ctx.board.failure = "no charger reserved"
            return Status.FAILURE
        if ctx.docked == claim:
            return Status.SUCCESS
        if self.child is None or self.for_claim != claim:
            node = ctx.planner.nodes.get(claim)
            self.child = (Dock(claim, ctx.params.dock_speed_m_s, ctx.params.dock_staging_m)
                          if node is not None and node.type is NodeType.DOCK else Sequence([GoToStation(claim),
                                                                                            _MarkDocked(claim)]))
            self.for_claim = claim
        return self.child.tick(ctx)

    def halt(self, ctx: Context) -> None:
        if self.child is not None:
            self.child.halt(ctx)


class _MarkDocked(Node):
    """A charger without docking manoeuvre: standing on its node counts as docked (contacts / plug)."""

    def __init__(self, node_id: str) -> None:
        self.node_id = node_id

    def tick(self, ctx: Context) -> Status:
        ctx.set_docked(self.node_id)
        return Status.SUCCESS


class Dock(Sequence):
    """Route to the dock's staging pose (`dock_staging_m` before the dock node on its single incoming lane, at the
    dock speed), then the final docking on the marker."""

    name = "Dock"

    def __init__(self, target: str, dock_speed_m_s: float, staging_m: float = 0.0) -> None:
        self.target = target
        super().__init__([GoToStation(target, final_speed_m_s=dock_speed_m_s, end_cut_m=staging_m),
                          DockRobot(target)])


class ChargeAt(Sequence):
    """Reserve a charger (or the given one), drive and dock there, charge up to `pct`."""

    name = "ChargeAt"

    def __init__(self, target: str, pct: float) -> None:
        super().__init__([ClaimCharger(target), DriveToClaim(), ChargeUntil(pct)])


class ChargeUntil(Node):
    """Stay at the charger until the battery reaches `pct`. Not at a charger or dock: skipped (event), like the
    fake AGV."""

    name = "ChargeUntil"

    def __init__(self, pct: float) -> None:
        self.pct = pct
        self.reset()

    def reset(self) -> None:
        self.started = -1.0
        self.warned = False

    def tick(self, ctx: Context) -> Status:
        b = ctx.board
        here = ctx.planner.nodes.get(ctx.docked) if ctx.docked else next(
            (n for n in ctx.planner.graph.nodes if n.type in (NodeType.CHARGER, NodeType.DOCK) and ctx.node_at(n.id)),
            None)
        if here is None:
            ctx.emit(f"charge_until_pct {self.pct:.0f}% skipped: not at a charger or dock")
            return Status.SUCCESS
        if ctx.state.battery_pct >= self.pct:
            if b.charging:
                ctx.emit(f"charged to {ctx.state.battery_pct:.0f}% at {here.id}")
            b.charging = False
            return Status.SUCCESS
        if self.started < 0:
            self.started = ctx.now
            ctx.emit(f"charging at {here.id} until {self.pct:.0f}% (now {ctx.state.battery_pct:.0f}%)")
        b.charging = True
        b.waiting = f"battery {self.pct:.0f}%"
        if not ctx.state.charging and ctx.now - self.started >= ctx.params.charge_start_timeout_s:
            ctx.alarms.add("CHARGE-FAILED")  # raised while it lasts; the AGV keeps waiting at the charger
            if not self.warned:
                self.warned = True
                ctx.emit(f"at {here.id} but the battery is not charging (check the charger contacts)")
        return Status.RUNNING

    def halt(self, ctx: Context) -> None:
        ctx.board.charging = False


class WaitSeconds(Node):
    name = "WaitSeconds"

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.reset()

    def reset(self) -> None:
        self.started = -1.0

    def tick(self, ctx: Context) -> Status:
        if self.started < 0:
            self.started = ctx.now
        if ctx.now - self.started >= self.seconds:
            return Status.SUCCESS
        ctx.board.waiting = f"{self.seconds - (ctx.now - self.started):.0f} s"
        return Status.RUNNING


class WaitForSignal(Node):
    """Wait until the signal is set (consumed on use). After `timeout_s` (0 = never) MISSION-SIGNAL-TIMEOUT is
    raised and the AGV keeps waiting."""

    name = "WaitForSignal"

    def __init__(self, signal: str, timeout_s: float) -> None:
        self.signal = signal
        self.timeout_s = timeout_s
        self.reset()

    def reset(self) -> None:
        self.started = -1.0

    def tick(self, ctx: Context) -> Status:
        if self.started < 0:
            self.started = ctx.now
        if self.signal in ctx.signals:
            ctx.signals.discard(self.signal)
            ctx.emit(f"signal {self.signal} received")
            return Status.SUCCESS
        ctx.board.waiting = f"signal {self.signal}"
        if self.timeout_s > 0 and ctx.now - self.started >= self.timeout_s:
            ctx.alarms.add("MISSION-SIGNAL-TIMEOUT")
        return Status.RUNNING
