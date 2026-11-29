"""Peer table (docs/traffic_protocol.md section 1): what every other AGV last said, and how fresh it is.

Freshness uses the local receive time (clocks of different AGVs are not compared). A peer is fresh for
`peer_stale_s`, then stale, and gone after `peer_gone_s`. Gone peers stay in the table: their last state still
blocks the zones they held, requested or stood in (lock condition 5) until an engineer marks them out of service
in the roster. A graceful OFFLINE message removes a peer at once.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field

from .messages import OFFLINE, LockGrant, LockRelease, LockRequest, PeerState
from .params import TrafficParams


class Freshness(enum.Enum):
    FRESH = "fresh"
    STALE = "stale"
    GONE = "gone"


@dataclass
class PeerRequest:
    seq: int
    loaded: bool
    received: float


@dataclass
class Peer:
    agv_id: int
    state: PeerState
    received: float  # local time of the last PeerState
    requests: dict[str, PeerRequest] = field(default_factory=dict)  # zone -> latest request (renewals)
    holding: dict[str, float] = field(default_factory=dict)  # zone -> local time of the last renewal / grant

    def freshness(self, now: float, p: TrafficParams) -> Freshness:
        age = now - self.received
        if age < p.peer_stale_s:
            return Freshness.FRESH
        return Freshness.STALE if age < p.peer_gone_s else Freshness.GONE


class PeerTable:
    def __init__(self, own_id: int, params: TrafficParams) -> None:
        self.own_id = own_id
        self.p = params
        self.peers: dict[int, Peer] = {}

    # ---------------------------------------------------------------- inputs
    def on_state(self, msg: PeerState, now: float) -> None:
        if msg.agv_id == self.own_id:
            return
        if msg.state == OFFLINE:
            self.peers.pop(msg.agv_id, None)  # graceful shutdown: holds nothing, gone at once
            return
        peer = self.peers.get(msg.agv_id)
        if peer is None:
            peer = self.peers[msg.agv_id] = Peer(msg.agv_id, msg, now)
        peer.state, peer.received = msg, now
        # The PeerState is the authoritative list of holdings; listing a zone renews it like a lock request does.
        for z in msg.holding_locks:
            peer.holding[z] = now
        for z in list(peer.holding):
            if z not in msg.holding_locks:
                del peer.holding[z]
        for z in list(peer.requests):
            if z not in msg.requested_locks and z not in msg.holding_locks:
                del peer.requests[z]

    def on_request(self, msg: LockRequest, now: float) -> None:
        if msg.agv_id == self.own_id:
            return
        peer = self.peers.get(msg.agv_id)
        if peer is None:
            return  # unknown until its first PeerState
        if msg.zone_id in peer.holding:
            peer.holding[msg.zone_id] = now  # holders renew with requests
        else:
            peer.requests[msg.zone_id] = PeerRequest(msg.request_seq, msg.loaded, now)

    def on_grant(self, msg: LockGrant, now: float) -> None:
        peer = self.peers.get(msg.agv_id)
        if peer is not None and msg.agv_id != self.own_id:
            peer.holding[msg.zone_id] = now
            peer.requests.pop(msg.zone_id, None)

    def on_release(self, msg: LockRelease, now: float) -> None:
        peer = self.peers.get(msg.agv_id)
        if peer is not None and msg.agv_id != self.own_id:
            peer.holding.pop(msg.zone_id, None)
            peer.requests.pop(msg.zone_id, None)

    # ---------------------------------------------------------------- queries
    def with_freshness(self, now: float, f: Freshness) -> list[Peer]:
        return [peer for peer in self.peers.values() if peer.freshness(now, self.p) is f]

    def holds(self, peer: Peer, zone: str, now: float) -> bool:
        """Does the peer hold the zone? A fresh holder that stopped renewing for the lease has released it; a
        stale or gone holder keeps it (it may still be inside)."""
        if zone not in peer.holding:
            return False
        if peer.freshness(now, self.p) is Freshness.FRESH:
            return now - peer.holding[zone] <= self.p.lock_lease_s
        return True

    def live_requests(self, peer: Peer, now: float) -> dict[str, PeerRequest]:
        """Requests renewed within the lease (fresh peers only)."""
        if peer.freshness(now, self.p) is not Freshness.FRESH:
            return {}
        return {z: r for z, r in peer.requests.items() if now - r.received <= self.p.lock_lease_s}
