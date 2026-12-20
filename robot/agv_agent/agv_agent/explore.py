"""Where to drive next while mapping automatically (frontier exploration). No ROS.

`Explorer` turns the frontiers of the newest SLAM map (frontier.py) into goals, gives up on unreachable ones and decides
when the map is complete. Nav2 plans and drives; it never plans through unexplored space, so only floor the LiDAR has
seen is driven on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from fleet_api.models import AutoMap as Phase

from .frontier import ExploreParams, Frontier, Point
from .robot import NavResult


@dataclass
class Explorer:
    """Decides; the agent core carries out. `tick` returns a goal to send, "cancel" to drop the current one, or None."""

    params: ExploreParams = field(default_factory=ExploreParams)
    phase: Phase = Phase.OFF
    note: str = ""
    goal: Point | None = None
    _visited: list[Point] = field(default_factory=list)
    _since: float = 0.0
    _goal_since: float = 0.0
    _look_after: float = 0.0
    _seen_map: int = -1
    _empty: int = 0
    _failures: int = 0

    @property
    def active(self) -> bool:
        return self.phase in (Phase.STARTING, Phase.RUNNING)

    def start(self, now: float) -> None:
        self.phase, self.note, self.goal = Phase.STARTING, "starting the mapping and navigation software", None
        self._since, self._look_after, self._seen_map = now, now, -1
        self._empty = self._failures = 0
        self._visited = []

    def stop(self, reason: str) -> None:
        if self.active:
            self.phase, self.note, self.goal = Phase.STOPPED, reason, None

    def wants_map(self, now: float) -> bool:
        """Frontiers of the newest map are needed now."""
        return self.active and now >= self._look_after

    def tick(self, now: float, ready: bool, nav: NavResult, map_no: int,
             frontiers: list[Frontier] | None) -> Point | str | None:
        """`frontiers` = result for map number `map_no` (None = not computed yet)."""
        p = self.params
        if not self.active:
            return None
        if now - self._since > p.max_time_s:
            self.stop(f"time limit of {p.max_time_s / 60:.0f} min reached")
            return "cancel"
        if self.phase is Phase.STARTING:
            if not ready:
                if now - self._since > p.start_timeout_s:
                    self.stop("the mapping software did not start in time")
                return None
            self.phase, self.note = Phase.RUNNING, "looking at the first map"
        if self.goal is not None:
            if nav is NavResult.SUCCEEDED:
                self._failures = 0
                self._leave(now)
            elif nav in (NavResult.FAILED, NavResult.CANCELLED):
                self._failures += 1
                self._leave(now)
                if self._failures >= p.max_failures:
                    self.stop(f"{p.max_failures} places in a row could not be reached; drive the robot by hand to an "
                              "open spot and start again")
                    return None
            elif now - self._goal_since > p.goal_timeout_s:
                self._failures += 1
                self._leave(now)
                return "cancel"
        if frontiers is None or map_no == self._seen_map or now < self._look_after:
            return None
        self._seen_map = map_no
        open_ = [f for f in frontiers if all(math.hypot(f.x - x, f.y - y) > p.reached_m for x, y in self._visited)]
        if self.goal is not None:
            gx, gy = self.goal
            self._look_after = now + p.recheck_s
            if not open_ or any(math.hypot(f.x - gx, f.y - gy) < f.size_m / 2 + p.reached_m for f in open_):
                return None  # still worth it, or nothing better
        if not open_:
            self._empty += 1
            self._look_after = now + p.retry_s
            if self._empty >= p.done_looks:
                self.phase = Phase.DONE
                self.note = "map complete: nothing reachable is left to explore" if not self._failures else \
                    "everything reachable is mapped; some places could not be reached"
            return None
        self._empty = 0
        best = min(open_, key=lambda f: f.distance_m - p.size_gain * f.size_m)
        self.goal, self._goal_since, self._look_after = (best.x, best.y), now, now + p.recheck_s
        self.note = f"driving to unexplored floor {best.distance_m:.1f} m away, {len(open_)} open " \
                    f"{'place' if len(open_) == 1 else 'places'} left"
        return self.goal

    def _leave(self, now: float) -> None:
        if self.goal is not None:
            self._visited.append(self.goal)
        self.goal, self._look_after = None, now
