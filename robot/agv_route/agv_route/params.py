"""Parameters of route following and mission running. Every value has a default, a unit in its name and a check.

Traffic distances and times follow docs/traffic_protocol.md section 6.
"""

from __future__ import annotations

from dataclasses import dataclass, fields


@dataclass(frozen=True)
class RouteParams:
    path_spacing_m: float = 0.10  # pose spacing of the path sent to the controller
    join_max_dist_m: float = 1.5  # the AGV may join the graph at a node this close (else it must stand on a lane)
    join_speed_m_s: float = 0.2  # speed on the short join segment from the AGV to the graph
    arrive_tolerance_m: float = 0.25  # "at a node" (charger checks, arrival sanity check)
    lane_capture_margin_m: float = 0.15  # the AGV is "on a lane" within width/2 + this
    footprint_radius_m: float = 0.45  # TODO(hardware): half diagonal of the AGV footprint, from measurements
    lock_request_distance_m: float = 3.0  # request the zone chain this far before its entrance
    lock_stop_distance_m: float = 0.5  # stop this far before a zone that is not granted (stop line)
    lock_release_margin_m: float = 0.3  # release once the footprint is this far out of the zone
    queue_reroute_s: float = 60.0  # blocked behind a stopped leader this long -> TRAFFIC-BLOCKED + reroute
    max_reroutes: int = 3  # reroute attempts per go_to before the step fails
    reroute_block_s: float = 120.0  # a lane that made us reroute is avoided this long
    overtake_min_width_m: float = 3.6  # lanes narrower than this are never used for passing (= agv_traffic)
    overtake_side_margin_m: float = 0.15  # passing offset keeps this much space to the lane edge
    dock_speed_m_s: float = 0.15  # speed on the last lane into a dock (up to the staging pose)
    dock_staging_m: float = 0.7  # staging pose this far before the dock node (docking server staging_x_offset)
    charger_claim_timeout_s: float = 5.0  # a charger not granted this fast: try the next free one
    approach_decel_m_s2: float = 0.25  # speed limit sqrt(2 a d) before the end of a path (goal or stop line)
    approach_min_speed_m_s: float = 0.05  # never limit below this while still short of the end
    speed_step_m_s: float = 0.02  # speed limits are sent in steps of this size (not every tick)
    charge_start_timeout_s: float = 30.0  # docked but not charging after this long -> event (TODO(hardware))
    wait_event_period_s: float = 30.0  # repeat "still waiting" events at most this often

    def __post_init__(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name == "max_reroutes":
                if not 0 <= value <= 20:
                    raise ValueError("max_reroutes must be 0..20")
            elif not value > 0:
                raise ValueError(f"{f.name} must be > 0")
        if self.lock_stop_distance_m >= self.lock_request_distance_m:
            raise ValueError("lock_stop_distance_m must be below lock_request_distance_m")
