"""The traffic boundary of route following: zone locks, following, passing and blockages.

`agv_traffic` (P3.3) implements `TrafficPort` with the peer protocol of docs/traffic_protocol.md. Until then,
and for tests, two local implementations exist:

- `LockedTraffic` (default, `traffic_mode = peer` without agv_traffic): never grants a lock zone. An AGV
  stops at the stop line of every zone (safety rule 7: it cannot confirm the zone is free). Lanes without a
  zone are driven normally.
- `SoloTraffic` (`traffic_mode = solo`): the site has exactly one AGV, so every zone is free. Only for a
  single-AGV site or simulation; never on a site with several AGVs.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol


class TrafficPort(Protocol):
    def request(self, zones: Sequence[str], now: float) -> bool:
        """Request a chain of zones (called every cycle while wanted). True once all of them are held."""
        ...

    def release(self, zone: str, now: float) -> None: ...

    def held(self) -> frozenset[str]: ...

    def wait_reason(self, zones: Sequence[str]) -> str:
        """Why the chain is not granted (for events and the UI)."""
        ...

    def follow_limit_m_s(self, lane_id: str, s_m: float, next_lane_id: str, now: float) -> float | None:
        """Speed limit from a leader ahead in our lane or the next one (following), None = no leader."""
        ...

    def leader_stopped_s(self, lane_id: str, now: float) -> float:
        """How long the leader ahead in our lane has been standing still (0 = no stopped leader)."""
        ...

    def overtake_offset_m(self, lane_id: str, max_offset_m: float, now: float) -> float | None:
        """Lateral offset while passing (corridor lock granted, overtake in progress), else None."""
        ...


@dataclass
class LockedTraffic:
    """No zone is ever granted (no traffic manager): safe default until agv_traffic runs."""

    reason: str = "zone locks need the peer traffic manager (agv_traffic), which is not running"

    def request(self, zones: Sequence[str], now: float) -> bool:
        return not zones

    def release(self, zone: str, now: float) -> None:
        return None

    def held(self) -> frozenset[str]:
        return frozenset()

    def wait_reason(self, zones: Sequence[str]) -> str:
        return self.reason

    def follow_limit_m_s(self, lane_id: str, s_m: float, next_lane_id: str, now: float) -> float | None:
        return None

    def leader_stopped_s(self, lane_id: str, now: float) -> float:
        return 0.0

    def overtake_offset_m(self, lane_id: str, max_offset_m: float, now: float) -> float | None:
        return None


@dataclass
class SoloTraffic:
    """The only AGV on the site: every zone is free."""

    holding: set[str] = field(default_factory=set)
    log: list[tuple[str, str]] = field(default_factory=list)  # ("request" | "release", zone), for tests/events

    def request(self, zones: Sequence[str], now: float) -> bool:
        for z in zones:
            if z not in self.holding:
                self.holding.add(z)
                self.log.append(("request", z))
        return True

    def release(self, zone: str, now: float) -> None:
        if zone in self.holding:
            self.holding.discard(zone)
            self.log.append(("release", zone))

    def held(self) -> frozenset[str]:
        return frozenset(self.holding)

    def wait_reason(self, zones: Sequence[str]) -> str:
        return ""

    def follow_limit_m_s(self, lane_id: str, s_m: float, next_lane_id: str, now: float) -> float | None:
        return None

    def leader_stopped_s(self, lane_id: str, now: float) -> float:
        return 0.0

    def overtake_offset_m(self, lane_id: str, max_offset_m: float, now: float) -> float | None:
        return None


def make_traffic(mode: str) -> TrafficPort:
    if mode == "solo":
        return SoloTraffic()
    if mode == "peer":
        return LockedTraffic()
    raise ValueError("traffic_mode must be peer or solo")
