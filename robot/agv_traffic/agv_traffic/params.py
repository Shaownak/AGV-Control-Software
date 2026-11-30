"""Traffic parameters (docs/traffic_protocol.md section 6). Every value has a default, a unit and a check."""

from __future__ import annotations

from dataclasses import dataclass, fields

from fleet_api.limits import DEFAULT_MAX_ACCEL_M_S2


@dataclass(frozen=True)
class TrafficParams:
    peer_rate_hz: float = 10.0  # PeerState broadcast rate
    peer_stale_s: float = 1.0  # a peer is fresh while its last PeerState is younger than this
    peer_gone_s: float = 30.0  # stale this long = gone
    lock_renew_hz: float = 2.0  # zone requests / holdings are renewed at this rate
    lock_lease_s: float = 1.5  # a fresh holder that stops renewing this long has released
    lock_settle_s: float = 1.0  # minimum wait between the first request and a grant
    lock_withdraw_s: float = 1.0  # a request nobody asked for (route) this long is withdrawn
    lock_grant_fresh_s: float = 0.2  # a chain is granted only if the route asked for it this recently
    follow_detect_distance_m: float = 3.0  # leaders within this distance (along our path) are followed
    follow_gap_m: float = 1.5  # gap kept between footprints (+ braking distance)
    follow_gap_off_route_m: float = 0.7  # gap to a peer straight on past our lane end, off our route (we turn)
    max_decel_m_s2: float = DEFAULT_MAX_ACCEL_M_S2  # braking assumed for the following gap (0.44 m/s^2)
    stopped_speed_m_s: float = 0.02  # below this a peer counts as standing still
    overtake_stopped_s: float = 10.0  # leader stopped this long -> overtake trigger
    overtake_slower_ratio: float = 0.30  # leader this much slower than our lane speed ...
    overtake_slow_s: float = 5.0  # ... for this long -> overtake trigger
    overtake_min_width_m: float = 3.6  # passing only on lanes at least this wide (see overtake_lateral_clearance_m)
    overtake_side_margin_m: float = 0.15  # passing offset keeps this much space to the lane edge (as agv_route)
    overtake_lateral_clearance_m: float = 0.30  # gap between the footprints beside the leader (centred in the lane)
    overtake_merge_gap_m: float = 1.5  # merge back once the leader is this far behind our footprint
    overtake_retry_s: float = 10.0  # after an aborted or refused overtake, wait this long before trying again
    overtake_notify_s: float = 1.0  # NOTIFYING lasts this long (the leader sees us and holds its speed)
    overtake_end_margin_m: float = 2.0  # the lane must continue this far beyond the merge point
    overtake_shifted_ratio: float = 0.8  # SHIFTING ends at this fraction of the passing offset
    overtake_centred_m: float = 0.10  # MERGING / ABORTING end when back within this of the lane centre
    footprint_radius_m: float = 0.45  # TODO(hardware): half diagonal of the AGV footprint, from measurements
    person_hold_s: float = 1.5  # a person detection blocks passing for this long

    def __post_init__(self) -> None:
        for f in fields(self):
            if not getattr(self, f.name) > 0:
                raise ValueError(f"{f.name} must be > 0")
        if self.peer_gone_s <= self.peer_stale_s:
            raise ValueError("peer_gone_s must exceed peer_stale_s")
        if not self.overtake_slower_ratio < 1.0 or not self.overtake_shifted_ratio <= 1.0:
            raise ValueError("overtake_slower_ratio must be < 1 and overtake_shifted_ratio <= 1")
