"""Decentralised zone locks with leases (docs/traffic_protocol.md section 2). There is no lock server.

An AGV requests a chain of zones and renews the request at `lock_renew_hz` with an increasing `request_seq`.
Every peer acknowledges at most one requester per zone (the highest-priority fresh one; priority: an AGV standing
inside a lock zone first (it must get out, e.g. after a reboot inside one), then loaded, then the lower id) unless
it holds the zone or has its own higher-priority request. The requester decides the grant itself, only when all of
these hold:

1. not isolated (at least one fresh peer, unless it is the only active AGV of the roster);
2. quorum: fresh active peers + itself > half of the active roster;
3. every fresh peer acks a request seq of the current request (for every zone of the chain);
4. no peer is stale but not yet gone;
5. no gone peer's last state held or requested the zone or stood inside it (unless out of service);
6. at least `lock_settle_s` since the first request;
7. (implementation) it does not ack another requester for that zone itself and no peer is known to hold it;
8. (implementation) no peer stands in the zone. A peer that rebooted (or lost its locks some other way) inside a zone
   comes back fresh without holding it; its pose still occupies the zone. Likewise an AGV standing in a zone it does
   not hold acks nobody for that zone.

Rule 7 closes the race where a lower-priority requester has acked a higher-priority one and would otherwise also
grant itself on acks collected earlier. Without a roster nothing is granted (no quorum can be computed).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from fleet_api.formats import Roster

from .messages import LockAck, LockGrant, LockRelease, LockRequest
from .params import TrafficParams
from .peers import Freshness, PeerTable

ZoneContains = Callable[[str, float, float], bool]  # zone, x, y -> the pose (with footprint) touches the zone
InSomeZone = Callable[[float, float], bool]  # x, y -> the pose (with footprint) touches some lock zone


@dataclass
class _Request:
    first_seq: int
    first_t: float
    wanted_t: float


def priority(loaded: bool, agv_id: int, inside: bool = False) -> tuple[bool, bool, int]:
    """Higher sorts first: an AGV standing inside a lock zone, then loaded before empty, then the lower id. Without the
    first rule an AGV that came back inside a zone (reboot) could yield the next zone of its way out to an AGV that
    waits for the zone it stands in: a deadlock."""
    return inside, loaded, -agv_id


class LockManager:
    def __init__(self, own_id: int, params: TrafficParams, peers: PeerTable, zone_contains: ZoneContains,
                 in_some_zone: InSomeZone | None = None) -> None:
        self.own_id = own_id
        self.p = params
        self.peers = peers
        self.zone_contains = zone_contains
        self.in_some_zone: InSomeZone = in_some_zone or (lambda x, y: False)
        self.roster: Roster | None = None
        self.seq = 0
        self.requests: dict[str, _Request] = {}
        self.chains: dict[tuple[str, ...], float] = {}  # chain -> last time it was wanted
        self.holding: dict[str, int] = {}  # zone -> seq it was granted with
        self.reasons: dict[str, str] = {}  # zone -> why it is not granted (last evaluation)
        self.acks: list[LockAck] = []
        self._next_renew = 0.0
        self.outbox: list[LockRequest | LockGrant | LockRelease] = []

    # ---------------------------------------------------------------- local API (route)
    def want(self, zones: Sequence[str], now: float) -> bool:
        """Request a chain (called every cycle while wanted). True once every zone of it is held."""
        chain = tuple(zones)
        if not chain:
            return True
        self.chains[chain] = now
        for z in chain:
            if z in self.holding:
                continue
            req = self.requests.get(z)
            if req is None:
                self.requests[z] = _Request(self.seq + 1, now, now)
                self._next_renew = 0.0  # announce at once
            else:
                req.wanted_t = now
        return all(z in self.holding for z in chain)

    def release(self, zone: str, now: float) -> None:
        self.requests.pop(zone, None)
        seq = self.holding.pop(zone, None)
        if seq is not None:
            self.outbox.append(LockRelease(self.own_id, zone, self.seq, now))
        for chain in [c for c in self.chains if zone in c]:
            del self.chains[chain]

    def reason(self, zones: Sequence[str]) -> str:
        texts = sorted({self.reasons[z] for z in zones if z in self.reasons and z not in self.holding})
        return "; ".join(texts)

    # ---------------------------------------------------------------- cycle
    def tick(self, now: float, loaded: bool, pose: tuple[float, float]) -> None:
        # Withdraw requests the route stopped asking for.
        for chain, t in list(self.chains.items()):
            if now - t > self.p.lock_withdraw_s:
                del self.chains[chain]
        wanted = {z for c in self.chains for z in c}
        for z in [z for z in self.requests if z not in wanted]:
            del self.requests[z]
            self.outbox.append(LockRelease(self.own_id, z, self.seq, now))  # tells peers at once
        # Renew requests and holdings.
        if now >= self._next_renew and (self.requests or self.holding):
            self.seq += 1
            self._next_renew = now + 1.0 / self.p.lock_renew_hz
            for z in sorted(set(self.requests) | set(self.holding)):
                self.outbox.append(LockRequest(self.own_id, z, loaded, self.seq, self.p.lock_lease_s, now))
        self.acks = self._compute_acks(now, loaded, pose)
        # Grants: a whole chain at once.
        acked = {a.zone_id for a in self.acks}
        for chain, t in list(self.chains.items()):
            if now - t > self.p.lock_grant_fresh_s:
                continue  # the route no longer waits for it: do not take a zone nobody will use
            pending = [z for z in chain if z not in self.holding]
            if pending and all(self._grantable(z, now, acked) for z in pending):
                for z in pending:
                    self.holding[z] = self.seq
                    self.requests.pop(z, None)
                    self.reasons.pop(z, None)
                    self.outbox.append(LockGrant(self.own_id, z, self.seq, now))

    def _compute_acks(self, now: float, loaded: bool, pose: tuple[float, float]) -> list[LockAck]:
        by_zone: dict[str, list[tuple[tuple[bool, bool, int], int, int]]] = {}
        for peer in self.peers.with_freshness(now, Freshness.FRESH):
            inside = self.in_some_zone(peer.state.x, peer.state.y)
            for z, r in self.peers.live_requests(peer, now).items():
                by_zone.setdefault(z, []).append((priority(r.loaded, peer.agv_id, inside), peer.agv_id, r.seq))
        own = priority(loaded, self.own_id, self.in_some_zone(pose[0], pose[1]))
        acks: list[LockAck] = []
        for z, cands in sorted(by_zone.items()):
            if z in self.holding or self.zone_contains(z, pose[0], pose[1]):
                continue  # we hold it, or stand in it without holding it (back from a reboot): nobody may enter
            best = max(cands)
            if z in self.requests and own > best[0]:
                continue  # our own request wins
            acks.append(LockAck(best[1], z, best[2]))
        return acks

    def _grantable(self, zone: str, now: float, acking: set[str]) -> bool:
        req = self.requests.get(zone)
        if req is None:
            return False

        def no(reason: str) -> bool:
            self.reasons[zone] = reason
            return False

        roster = self.roster
        if roster is None:
            return no("no site roster on this AGV")
        active = roster.active
        if self.own_id not in active:
            return no("this AGV is not active in the site roster")
        fresh = self.peers.with_freshness(now, Freshness.FRESH)
        stale = self.peers.with_freshness(now, Freshness.STALE)
        gone = self.peers.with_freshness(now, Freshness.GONE)
        if zone in acking:
            return no("yielding to a higher-priority AGV")
        for peer in fresh + stale + gone:
            if peer.agv_id not in roster.out_of_service and self.peers.holds(peer, zone, now):
                return no(f"AGV-{peer.agv_id:02d} holds it")
        for peer in fresh:
            st = peer.state
            if peer.agv_id not in roster.out_of_service and self.zone_contains(zone, st.x, st.y):
                return no(f"AGV-{peer.agv_id:02d} stands in it")
        if not fresh and active != {self.own_id}:
            return no("isolated: no other AGV heard")
        fresh_active = sum(1 for peer in fresh if peer.agv_id in active)
        if 2 * (fresh_active + 1) <= len(active):
            return no(f"no quorum ({fresh_active + 1} of {len(active)} active AGVs heard)")
        stale_blocking = [peer.agv_id for peer in stale if peer.agv_id not in roster.out_of_service]
        if stale_blocking:
            return no(f"AGV-{stale_blocking[0]:02d} went silent less than {self.p.peer_gone_s:.0f} s ago")
        for peer in gone:
            if peer.agv_id in roster.out_of_service:
                continue
            st = peer.state
            if zone in st.holding_locks or zone in st.requested_locks or self.zone_contains(zone, st.x, st.y):
                return no(f"AGV-{peer.agv_id:02d} is gone and was last in or near it")
        for peer in fresh:
            if not any(a.agv_id == self.own_id and a.zone_id == zone and a.request_seq >= req.first_seq
                       for a in peer.state.acks):
                return no(f"waiting for AGV-{peer.agv_id:02d} to agree")
        if now - req.first_t < self.p.lock_settle_s:
            return no("settling")
        return True
