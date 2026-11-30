"""Pass criteria per scenario: a list of problems (empty = pass). Shared by the tests and the CLI."""

from __future__ import annotations

from collections.abc import Callable

from . import scenarios as sc
from .world import WorldParams

FOLLOW_MIN_GAP_M = 1.4  # following keeps follow_gap_m (1.5 m) minus the controller's overshoot
PASS_MIN_GAP_M = 0.25  # beside the leader while passing: overtake_lateral_clearance_m (0.3 m) minus tolerance
SOAK_STALL_LIMIT_S = 180.0  # an AGV on a mission standing still longer than this = deadlock


def _safe(r: sc.Result, min_gap_m: float = 0.0) -> list[str]:
    out = []
    if r.metrics.collisions:
        out.append(f"{r.metrics.collisions} collision ticks")
    if r.metrics.zone_conflicts:
        out.append(f"{r.metrics.zone_conflicts} ticks with two AGVs in one lock zone")
    if r.metrics.min_gap_m < min_gap_m:
        out.append(f"AGVs came within {r.metrics.min_gap_m:.2f} m (< {min_gap_m} m)")
    tripped = {a: n for a, n in r.safety_stops.items() if n}
    if tripped:
        out.append(f"protective field stops (traffic should have prevented them): {tripped}")
    return out


def _arrived(r: sc.Result, goals: dict[int, tuple[float, float]]) -> list[str]:
    out = []
    for aid, (gx, gy) in goals.items():
        x, y = r.final[aid]
        if aid not in r.arrivals or abs(x - gx) > 0.05 or abs(y - gy) > 0.05:
            out.append(f"AGV-{aid:02d} did not reach ({gx}, {gy}): at ({x:.2f}, {y:.2f}), {r.states[aid]}")
    return out


def check_intersection(r: sc.Result) -> list[str]:
    out = _safe(r) + _arrived(r, {1: (12, 0), 2: (6, 6)})
    if r.extra["both_held_ticks"]:
        out.append("both AGVs held zone Z at once")
    return out


def check_overtake(r: sc.Result) -> list[str]:
    out = _safe(r, PASS_MIN_GAP_M) + _arrived(r, {1: (32, 4), 2: (36, 0)})
    if not r.has_event(1, "overtake MERGING -> DONE"):
        out.append("AGV-01 did not complete an overtake")
    if r.extra["lead_order"] != [2, 1]:
        out.append(f"lead order {r.extra['lead_order']}, expected AGV-02 then AGV-01 ahead")
    if r.arrivals.get(1, 1e9) >= r.arrivals.get(2, 0):
        out.append("the fast AGV did not arrive first")
    return out


def check_queue(r: sc.Result) -> list[str]:
    out = _safe(r, 0.7) + _arrived(r, {1: (32, 4), 2: (36, 0)})  # 0.7 = follow_gap_off_route_m at the turn
    if any("overtake" in e for e in r.events[1]):
        out.append("AGV-01 tried to overtake in a lane without passing")
    if r.extra["lead_order"] != [2]:
        out.append(f"lead order {r.extra['lead_order']}: AGV-01 got ahead in a no-passing lane")
    return out


def check_breakdown_pass(r: sc.Result) -> list[str]:
    out = _safe(r, PASS_MIN_GAP_M) + _arrived(r, {1: (28, 0)})
    if not r.has_event(1, "overtake MERGING -> DONE"):
        out.append("AGV-01 did not pass the broken-down AGV")
    if r.final[2] != r.extra["broken_at"]:
        out.append("the broken-down AGV moved")
    return out


def check_breakdown_reroute(r: sc.Result) -> list[str]:
    out = _safe(r, FOLLOW_MIN_GAP_M) + _arrived(r, {1: (28, 0)})
    if "TRAFFIC-BLOCKED" not in r.alarms_seen[1]:
        out.append("AGV-01 never raised TRAFFIC-BLOCKED")
    if not r.has_event(1, "rerouting around lane BC"):
        out.append("AGV-01 did not reroute around lane BC")
    if any("overtake" in e for e in r.events[1]):
        out.append("AGV-01 tried to overtake in a lane without passing")
    return out


def check_person(r: sc.Result) -> list[str]:
    out = _safe(r) + _arrived(r, {1: (20, 0)})
    if "DETECTION-STOP" not in r.alarms_seen[1]:
        out.append("the person-stop rule never held the AGV")
    if r.extra["stopped_x"] is None:
        out.append("the AGV did not stop for the person")
    if r.metrics.person_min_gap_m < 1.0:
        out.append(f"the AGV came within {r.metrics.person_min_gap_m:.2f} m of the person")
    if r.arrivals.get(1, 0) < r.extra["person_left_s"]:
        out.append("the AGV arrived while the person was still in the lane")
    return out


def check_soak(r: sc.Result) -> list[str]:
    out = _safe(r, FOLLOW_MIN_GAP_M)
    if r.extra["deadlock"]:
        out.append(f"deadlock: an AGV stood still > {SOAK_STALL_LIMIT_S:.0f} s ({r.extra['stalled_s']})")
    if any(s != "RUNNING_MISSION" for s in r.extra["states"].values()):
        out.append(f"an AGV left its mission loop: {r.extra['states']}")
    low = {a: v for a, v in r.extra["visits"].items() if v < r.elapsed_s / 120}
    if low:
        out.append(f"too few stations reached (expected one per 2 min): {low}")
    return out


Scenario = Callable[[WorldParams | None], sc.Result]
CHECKS: dict[str, tuple[Scenario, Callable[[sc.Result], list[str]]]] = {
    "intersection": (sc.intersection, check_intersection),
    "overtake": (lambda p: sc.catch_up(True, p), check_overtake),
    "queue": (lambda p: sc.catch_up(False, p), check_queue),
    "breakdown-pass": (lambda p: sc.breakdown(True, p), check_breakdown_pass),
    "breakdown-reroute": (lambda p: sc.breakdown(False, p), check_breakdown_reroute),
    "person": (sc.person, check_person),
}
