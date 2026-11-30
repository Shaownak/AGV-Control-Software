"""Following, blockage detection and the overtaking state machine (docs/traffic_protocol.md sections 3-5).

Everything here only ever lowers speeds or shifts the path inside a lane that allows passing; the corridor of a
pass is protected by a zone lock `pass:<lane_id>` through the same lock protocol.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .geometry import Geometry, LaneGeom
from .messages import OvertakePhase, PeerState
from .params import TrafficParams
from .peers import Freshness, PeerTable


@dataclass
class SelfState:
    """Our own AGV as the agent sees it this cycle."""

    agv_id: int
    pose: tuple[float, float, float] = (0.0, 0.0, 0.0)
    vx: float = 0.0  # velocity, map frame
    vy: float = 0.0
    state: str = "IDLE"
    lane_id: str = ""  # lane being driven ("" = none)
    reverse: bool = False  # driving the lane from its `to` node to its `from` node
    next_lanes: list[str] = field(default_factory=list)
    lane_speed_m_s: float = 0.0  # speed allowed on the current lane
    loaded: bool = False
    person_seen_t: float = -math.inf  # last time a camera saw a person (passing side unknown: any person blocks)

    @property
    def speed_m_s(self) -> float:
        return math.hypot(self.vx, self.vy)


@dataclass
class Leader:
    agv_id: int
    gap_m: float  # between footprints, along our path
    speed_m_s: float
    same_lane: bool
    s_m: float  # leader position along our lane in our driving direction (same lane only)
    off_route: bool = False  # straight on past the end of our lane, not on our route


def pass_zone(lane_id: str) -> str:
    return f"pass:{lane_id}"


def _along(lane: LaneGeom, x: float, y: float, reverse: bool) -> tuple[float, float]:
    """(distance along the lane in our driving direction, lateral offset, + = left of our driving direction)."""
    s, lat = lane.frame(x, y)
    return (lane.length_m - s, -lat) if reverse else (s, lat)


class Motion:
    def __init__(self, params: TrafficParams, peers: PeerTable) -> None:
        self.p = params
        self.peers = peers
        self.leader: Leader | None = None
        self._stopped_since: dict[int, float] = {}
        self._slow_since: dict[int, float] = {}
        self.phase = OvertakePhase.NONE
        self.phase_t = 0.0
        self.overtaking_id = 0
        self.overtake_lane = ""
        self.max_offset_m = 0.0
        self.retry_after = -math.inf
        self.events: list[str] = []

    # ---------------------------------------------------------------- following
    def find_leader(self, me: SelfState, geo: Geometry, now: float) -> Leader | None:
        lane = geo.lanes.get(me.lane_id)
        if lane is None:
            return None
        x, y, _ = me.pose
        s_me, _ = _along(lane, x, y, me.reverse)
        r2 = 2 * self.p.footprint_radius_m
        best: Leader | None = None
        for peer in self.peers.peers.values():
            st = peer.state  # stale and gone peers keep their last pose: still obstacles
            cand: Leader | None = None
            if lane.contains(st.x, st.y):
                s_peer, _ = _along(lane, st.x, st.y, me.reverse)
                if s_peer > s_me:
                    cand = Leader(peer.agv_id, s_peer - s_me - r2, st.speed, True, s_peer)
            elif me.next_lanes:
                nxt = geo.lanes.get(me.next_lanes[0])
                if nxt is not None and nxt.contains(st.x, st.y):
                    end = (lane.x0, lane.y0) if me.reverse else (lane.x1, lane.y1)
                    # the next lane starts where ours ends; orientation from its end nearest to that node
                    rev = math.hypot(nxt.x1 - end[0], nxt.y1 - end[1]) < math.hypot(nxt.x0 - end[0], nxt.y0 - end[1])
                    s_peer, _ = _along(nxt, st.x, st.y, rev)
                    cand = Leader(peer.agv_id, lane.length_m - s_me + max(0.0, s_peer) - r2, st.speed, False, -1.0)
            if cand is None:
                # Straight on past our lane's end, off our route (we turn there, or it is our goal): still in front.
                s_peer, lat = _along(lane, st.x, st.y, me.reverse)
                if s_peer > lane.length_m and abs(lat) <= lane.width_m / 2 + self.p.footprint_radius_m:
                    cand = Leader(peer.agv_id, s_peer - s_me - r2, st.speed, False, -1.0, off_route=True)
            if cand is None or cand.gap_m + r2 > self.p.follow_detect_distance_m:
                continue
            if best is None or cand.gap_m < best.gap_m:
                best = cand
        return best

    def follow_limit(self, me: SelfState) -> float | None:
        """Speed that still stops `follow_gap_m` behind the leader if it stopped dead: sqrt(2 a (gap - g))."""
        ld = self.leader
        if ld is None or (self.phase in (OvertakePhase.SHIFTING, OvertakePhase.PASSING, OvertakePhase.MERGING)
                          and ld.agv_id == self.overtaking_id):
            return None
        gap = self.p.follow_gap_off_route_m if ld.off_route else self.p.follow_gap_m
        return math.sqrt(2.0 * self.p.max_decel_m_s2 * max(0.0, ld.gap_m - gap))

    def being_overtaken_limit(self, me: SelfState, now: float) -> float | None:
        """A peer overtaking us: hold our speed (never speed up while it passes)."""
        for peer in self.peers.with_freshness(now, Freshness.FRESH):
            if peer.state.overtaking_agv_id == me.agv_id and peer.state.overtake_phase in (
                    OvertakePhase.NOTIFYING, OvertakePhase.SHIFTING, OvertakePhase.PASSING, OvertakePhase.MERGING):
                return me.speed_m_s
        return None

    def leader_stopped_s(self, now: float) -> float:
        ld = self.leader
        if ld is None or not ld.same_lane:
            return 0.0
        since = self._stopped_since.get(ld.agv_id)
        return 0.0 if since is None else now - since

    def _track(self, me: SelfState, now: float) -> None:
        ld = self.leader
        for table in (self._stopped_since, self._slow_since):
            for aid in list(table):
                if ld is None or aid != ld.agv_id:
                    del table[aid]
        if ld is None:
            return
        if ld.speed_m_s < self.p.stopped_speed_m_s:
            self._stopped_since.setdefault(ld.agv_id, now)
        else:
            self._stopped_since.pop(ld.agv_id, None)
        moving = ld.speed_m_s >= self.p.stopped_speed_m_s  # a stopped leader has its own (10 s) trigger
        if moving and me.lane_speed_m_s > 0 and ld.speed_m_s < (1.0 - self.p.overtake_slower_ratio) * me.lane_speed_m_s:
            self._slow_since.setdefault(ld.agv_id, now)
        else:
            self._slow_since.pop(ld.agv_id, None)

    # ---------------------------------------------------------------- overtaking
    def _oncoming(self, me: SelfState, lane: LaneGeom, now: float) -> bool:
        """A peer in or about to enter the lane driving the other way (two-way lanes)."""
        if not lane.two_way:
            return False
        x, y, _ = me.pose
        for peer in self.peers.peers.values():
            st = peer.state
            if peer.agv_id == (self.leader.agv_id if self.leader else -1):
                continue
            uses = st.current_lane == lane.lane_id or lane.lane_id in st.next_lanes[:1] or lane.contains(st.x, st.y)
            if not uses:
                continue
            if peer.freshness(now, self.p) is not Freshness.FRESH:
                return True  # unknown intent: assume oncoming
            s_me, _ = _along(lane, x, y, me.reverse)
            s_peer, _ = _along(lane, st.x, st.y, me.reverse)
            ux, uy = lane.x1 - lane.x0, lane.y1 - lane.y0
            v_along = (st.vx * ux + st.vy * uy) / max(lane.length_m, 1e-9) * (-1.0 if me.reverse else 1.0)
            if s_peer > s_me and v_along <= self.p.stopped_speed_m_s:
                return True
        return False

    def _allowed(self, me: SelfState, lane: LaneGeom, now: float) -> str:
        """"" when passing is allowed now, else the reason."""
        if not lane.passing_allowed:
            return "lane has no passing"
        if lane.width_m < self.p.overtake_min_width_m:
            return "lane too narrow"
        r = self.p.footprint_radius_m
        if lane.width_m / 2 - self.p.overtake_side_margin_m - r < 2 * r + self.p.overtake_lateral_clearance_m:
            return "lane too narrow to pass beside the leader"
        if now - me.person_seen_t < self.p.person_hold_s:
            return "person detected"
        if self._oncoming(me, lane, now):
            return "oncoming AGV"
        ld = self.leader
        if ld is None or not ld.same_lane:
            return "no leader in the lane"
        need = ld.s_m + 2 * self.p.footprint_radius_m + self.p.overtake_merge_gap_m + self.p.overtake_end_margin_m
        if need > lane.length_m:
            return "lane too short to pass"
        return ""

    def _triggered(self, now: float) -> bool:
        ld = self.leader
        if ld is None:
            return False
        stopped = self._stopped_since.get(ld.agv_id)
        slow = self._slow_since.get(ld.agv_id)
        return (stopped is not None and now - stopped >= self.p.overtake_stopped_s) or (
            slow is not None and now - slow >= self.p.overtake_slow_s)

    def _set(self, phase: OvertakePhase, now: float, why: str = "") -> None:
        if phase is not self.phase:
            self.events.append(f"overtake {self.phase.name} -> {phase.name}" + (f": {why}" if why else ""))
            self.phase, self.phase_t = phase, now

    def step_overtake(self, me: SelfState, geo: Geometry, now: float, corridor_held: bool) -> None:
        """Advance the overtake state machine. The caller requests / releases the corridor lock as `wants_corridor`
        says."""
        lane = geo.lanes.get(self.overtake_lane or me.lane_id)
        ph = self.phase
        if ph is OvertakePhase.NONE:
            if (lane is not None and now >= self.retry_after and self._triggered(now)
                    and not self._allowed(me, lane, now)):
                assert self.leader is not None
                self.overtaking_id, self.overtake_lane = self.leader.agv_id, lane.lane_id
                self._set(OvertakePhase.REQUESTING, now, f"passing AGV-{self.overtaking_id:02d} on {lane.lane_id}")
            return
        if lane is None or me.lane_id != self.overtake_lane:
            self._abort_or_end(now, "left the lane")
            return
        x, y, _ = me.pose
        _, lat = _along(lane, x, y, me.reverse)
        if ph in (OvertakePhase.REQUESTING, OvertakePhase.NOTIFYING, OvertakePhase.SHIFTING, OvertakePhase.PASSING):
            why = self._allowed(me, lane, now) if ph in (OvertakePhase.REQUESTING, OvertakePhase.NOTIFYING) else (
                "person detected" if now - me.person_seen_t < self.p.person_hold_s else
                "oncoming AGV" if self._oncoming(me, lane, now) else "")
            if ph is not OvertakePhase.REQUESTING and not corridor_held:
                why = why or "corridor lock lost"
            if ph is OvertakePhase.REQUESTING and not self._triggered(now) and not why:
                why = "leader moving again"
            if why:
                if ph is OvertakePhase.REQUESTING:
                    self._finish(now, why)
                else:
                    self._set(OvertakePhase.ABORTING, now, why)
                return
        if ph is OvertakePhase.REQUESTING and corridor_held:
            self._set(OvertakePhase.NOTIFYING, now)
        elif ph is OvertakePhase.NOTIFYING and now - self.phase_t >= self.p.overtake_notify_s:
            self._set(OvertakePhase.SHIFTING, now)
        elif ph is OvertakePhase.SHIFTING and lat >= self.p.overtake_shifted_ratio * self.max_offset_m > 0:
            self._set(OvertakePhase.PASSING, now)
        elif ph is OvertakePhase.PASSING:
            peer = self.peers.peers.get(self.overtaking_id)
            if peer is None:
                self._set(OvertakePhase.MERGING, now, "leader gone")
                return
            s_me, _ = _along(lane, x, y, me.reverse)
            s_ld, _ = _along(lane, peer.state.x, peer.state.y, me.reverse)
            if s_me - s_ld - 2 * self.p.footprint_radius_m >= self.p.overtake_merge_gap_m:
                self._set(OvertakePhase.MERGING, now)
        elif ph in (OvertakePhase.MERGING, OvertakePhase.ABORTING) and abs(lat) <= self.p.overtake_centred_m:
            self._finish(now, "back in the lane centre")

    def _abort_or_end(self, now: float, why: str) -> None:
        self._finish(now, why)

    def _finish(self, now: float, why: str) -> None:
        if self.phase is not OvertakePhase.MERGING:
            self.retry_after = now + self.p.overtake_retry_s  # refused or aborted: not again at once
        if self.phase is not OvertakePhase.NONE:
            self._set(OvertakePhase.DONE if self.phase is OvertakePhase.MERGING else OvertakePhase.NONE, now, why)
        self.phase = OvertakePhase.NONE
        self.overtaking_id, self.overtake_lane = 0, ""

    @property
    def wants_corridor(self) -> bool:
        return self.phase in (OvertakePhase.REQUESTING, OvertakePhase.NOTIFYING, OvertakePhase.SHIFTING,
                              OvertakePhase.PASSING, OvertakePhase.MERGING)

    def offset_m(self, lane_id: str, max_offset_m: float) -> float | None:
        if lane_id != self.overtake_lane:
            return None
        self.max_offset_m = max_offset_m
        if self.phase in (OvertakePhase.SHIFTING, OvertakePhase.PASSING):
            return max_offset_m  # pass on the left
        return None

    def abort_hold_limit(self, me: SelfState, geo: Geometry) -> float | None:
        """While aborting beside the leader: stop until it is ahead again, then merge behind it."""
        if self.phase is not OvertakePhase.ABORTING or self.leader is not None:
            return None
        peer = self.peers.peers.get(self.overtaking_id)
        lane = geo.lanes.get(self.overtake_lane)
        if peer is None or lane is None:
            return None
        x, y, _ = me.pose
        s_me, _ = _along(lane, x, y, me.reverse)
        s_ld, _ = _along(lane, peer.state.x, peer.state.y, me.reverse)
        r2 = 2 * self.p.footprint_radius_m
        return 0.0 if s_ld - r2 <= s_me <= s_ld + r2 + self.p.follow_gap_m else None  # beside it: wait

    def update(self, me: SelfState, geo: Geometry, now: float) -> None:
        self.leader = self.find_leader(me, geo, now)
        self._track(me, now)


def own_state(me: SelfState, phase: OvertakePhase, overtaking_id: int) -> PeerState:
    x, y, th = me.pose
    return PeerState(agv_id=me.agv_id, x=x, y=y, theta=th, vx=me.vx, vy=me.vy, state=me.state, current_lane=me.lane_id,
                     next_lanes=list(me.next_lanes), loaded=me.loaded, speed_limit_m_s=me.lane_speed_m_s,
                     overtake_phase=phase, overtaking_agv_id=overtaking_id)
