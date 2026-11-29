"""ROS-free mirrors of the peer messages (agv_interfaces PeerState, LockAck, ZoneLockRequest/Grant/Release).

agv_agent's node converts them to and from ROS messages on `/fleet/peers` and `/fleet/locks/{request,grant,
release}`. Times are the sender's wall clock (informational); freshness is judged by the receive time.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field


class OvertakePhase(enum.IntEnum):
    NONE = 0
    REQUESTING = 1
    NOTIFYING = 2
    SHIFTING = 3
    PASSING = 4
    MERGING = 5
    DONE = 6
    ABORTING = 7


OFFLINE = "OFFLINE"  # AgvState name a peer sends on graceful shutdown


@dataclass(frozen=True)
class LockAck:
    agv_id: int  # requester being acknowledged
    zone_id: str
    request_seq: int


@dataclass
class PeerState:
    agv_id: int
    stamp: float = 0.0
    x: float = 0.0
    y: float = 0.0
    theta: float = 0.0
    vx: float = 0.0  # map frame
    vy: float = 0.0
    state: str = "IDLE"  # AgvState name
    current_lane: str = ""
    next_lanes: list[str] = field(default_factory=list)
    holding_locks: list[str] = field(default_factory=list)
    requested_locks: list[str] = field(default_factory=list)
    loaded: bool = False
    speed_limit_m_s: float = 0.0
    overtake_phase: OvertakePhase = OvertakePhase.NONE
    overtaking_agv_id: int = 0
    acks: list[LockAck] = field(default_factory=list)
    roster_version: int = 0

    @property
    def speed(self) -> float:
        return float((self.vx * self.vx + self.vy * self.vy) ** 0.5)


@dataclass(frozen=True)
class LockRequest:
    agv_id: int
    zone_id: str
    loaded: bool
    request_seq: int
    lease_s: float
    stamp: float = 0.0


@dataclass(frozen=True)
class LockGrant:
    agv_id: int
    zone_id: str
    request_seq: int
    stamp: float = 0.0


@dataclass(frozen=True)
class LockRelease:
    agv_id: int
    zone_id: str
    request_seq: int
    stamp: float = 0.0


Outgoing = PeerState | LockRequest | LockGrant | LockRelease
