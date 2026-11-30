"""PeerTraffic: agv_route's TrafficPort on top of the peer protocol (peer table, zone locks, following, passing).

Cycle (agv_agent, 20 Hz, under the agent lock):
    traffic.update_self(SelfState(...))     # our pose, lane, path, loaded flag
    runner.tick(...)                         # agv_route asks request()/follow_limit_m_s()/... through TrafficPort
    traffic.tick(now)                        # locks, overtaking, broadcasts
    node publishes traffic.drain()           # PeerState 10 Hz, ZoneLockRequest 2 Hz, grants, releases
Incoming ROS messages go to on_peer_state / on_request / on_grant / on_release with the local receive time.
"""

from __future__ import annotations

from collections.abc import Sequence

from fleet_api.formats import Roster, RouteGraph

from .geometry import Geometry
from .locks import LockManager
from .messages import OFFLINE, LockGrant, LockRelease, LockRequest, Outgoing, OvertakePhase, PeerState
from .motion import Motion, SelfState, own_state, pass_zone
from .params import TrafficParams
from .peers import Freshness, PeerTable

PASS_PREFIX = "pass:"
DOCK_PREFIX = "dock:"  # charger reservations (agv_route ClaimCharger): kept until undocked, not zone areas


class PeerTraffic:
    def __init__(self, own_id: int, params: TrafficParams | None = None) -> None:
        self.own_id = own_id
        self.p = params or TrafficParams()
        self.peers = PeerTable(own_id, self.p)
        self.geo = Geometry(None)
        self.locks = LockManager(own_id, self.p, self.peers, self._zone_contains, self._in_some_zone)
        self.motion = Motion(self.p, self.peers)
        self.me = SelfState(own_id)
        self.roster: Roster | None = None
        self.outbox: list[Outgoing] = []
        self.events: list[str] = []
        self.alarms: set[str] = set()
        self._next_state = 0.0
        self._corridor = ""

    # ---------------------------------------------------------------- configuration
    def set_graph(self, graph: RouteGraph | None) -> None:
        if graph is not self.geo.graph:
            self.geo = Geometry(graph)

    def set_roster(self, roster: Roster | None) -> None:
        self.roster = roster
        self.locks.roster = roster

    def update_self(self, me: SelfState) -> None:
        self.me = me

    def _zone_contains(self, zone: str, x: float, y: float) -> bool:
        return self.geo.in_zone(zone, x, y, self.p.footprint_radius_m)

    def _in_some_zone(self, x: float, y: float) -> bool:
        return self.geo.in_any_zone(x, y, self.p.footprint_radius_m)

    # ---------------------------------------------------------------- inputs (ROS callbacks, local time)
    def on_peer_state(self, msg: PeerState, now: float) -> None:
        self.peers.on_state(msg, now)

    def on_request(self, msg: LockRequest, now: float) -> None:
        self.peers.on_request(msg, now)

    def on_grant(self, msg: LockGrant, now: float) -> None:
        self.peers.on_grant(msg, now)

    def on_release(self, msg: LockRelease, now: float) -> None:
        self.peers.on_release(msg, now)

    # ---------------------------------------------------------------- TrafficPort (agv_route)
    def request(self, zones: Sequence[str], now: float) -> bool:
        return self.locks.want(zones, now)

    def release(self, zone: str, now: float) -> None:
        self.locks.release(zone, now)

    def held(self) -> frozenset[str]:
        return frozenset(z for z in self.locks.holding if not z.startswith((PASS_PREFIX, DOCK_PREFIX)))

    def wait_reason(self, zones: Sequence[str]) -> str:
        return self.locks.reason(zones) or "waiting for the other AGVs"

    def follow_limit_m_s(self, lane_id: str, s_m: float, next_lane_id: str, now: float) -> float | None:
        limits = [v for v in (self.motion.follow_limit(self.me), self.motion.being_overtaken_limit(self.me, now),
                              self.motion.abort_hold_limit(self.me, self.geo)) if v is not None]
        return min(limits) if limits else None

    def leader_stopped_s(self, lane_id: str, now: float) -> float:
        if self.motion.phase is not OvertakePhase.NONE:
            return 0.0  # passing it instead of rerouting
        return self.motion.leader_stopped_s(now)

    def overtake_offset_m(self, lane_id: str, max_offset_m: float, now: float) -> float | None:
        return self.motion.offset_m(lane_id, max_offset_m)

    # ---------------------------------------------------------------- cycle
    def tick(self, now: float) -> None:
        me = self.me
        self.motion.update(me, self.geo, now)
        corridor_held = False
        if self.motion.wants_corridor and self.motion.overtake_lane:
            self._corridor = pass_zone(self.motion.overtake_lane)
            corridor_held = self.locks.want((self._corridor,), now)
        self.motion.step_overtake(me, self.geo, now, corridor_held)
        if self._corridor and not self.motion.wants_corridor:
            self.locks.release(self._corridor, now)
            self._corridor = ""
        self.locks.tick(now, me.loaded, (me.pose[0], me.pose[1]))
        self.events.extend(self.motion.events)
        self.motion.events.clear()
        for m in self.locks.outbox:
            if isinstance(m, LockGrant) and not m.zone_id.startswith((PASS_PREFIX, DOCK_PREFIX)):
                self.events.append(f"zone {m.zone_id} granted (seq {m.request_seq})")
        self.outbox.extend(self.locks.outbox)
        self.locks.outbox.clear()
        if now >= self._next_state:
            self._next_state = now + 1.0 / self.p.peer_rate_hz
            self.outbox.append(self.peer_state(now))
        self.alarms = set()
        if self.roster is not None:
            known = set(self.roster.agv_ids)
            if any(peer.agv_id not in known for peer in self.peers.with_freshness(now, Freshness.FRESH)):
                self.alarms.add("TRAFFIC-UNKNOWN-PEER")

    def peer_state(self, now: float) -> PeerState:
        st = own_state(self.me, self.motion.phase, self.motion.overtaking_id)
        st.stamp = now
        st.holding_locks = sorted(self.locks.holding)
        st.requested_locks = sorted(self.locks.requests)
        st.acks = list(self.locks.acks)
        st.roster_version = self.roster.roster_version if self.roster else 0
        return st

    def offline_state(self, now: float) -> PeerState | None:
        """Final message on graceful shutdown: holds nothing, peers drop us at once. None while the AGV stands in a
        zone it holds: then peers must see it go silent, so its last pose keeps that zone blocked (rule 7)."""
        x, y, _ = self.me.pose
        if any(self._zone_contains(z, x, y) for z in self.locks.holding):
            return None
        return PeerState(agv_id=self.own_id, stamp=now, state=OFFLINE)

    def drain(self) -> list[Outgoing]:
        out, self.outbox = self.outbox, []
        return out
