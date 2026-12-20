"""Frontier exploration: on hand-made maps and over a whole simulated room seen with a LiDAR of limited range."""

import math

import numpy as np
import pytest

from agv_agent.explore import Explorer, Phase
from agv_agent.frontier import ExploreParams, Frontier, find_frontiers
from agv_agent.robot import NavResult

RES = 0.05
P = ExploreParams()


def blank(w_m: float, h_m: float) -> np.ndarray:
    return np.full((round(h_m / RES), round(w_m / RES)), -1, dtype=np.int8)


def rect(g: np.ndarray, x0: float, y0: float, x1: float, y1: float, v: int) -> None:
    g[round(y0 / RES):round(y1 / RES), round(x0 / RES):round(x1 / RES)] = v


def frontiers(g: np.ndarray, robot: tuple[float, float], p: ExploreParams = P) -> list[Frontier]:
    return find_frontiers(g.ravel().tolist(), g.shape[1], g.shape[0], RES, (0.0, 0.0), robot, p)


def room(door: float) -> np.ndarray:
    """A 3 x 3 m room with a door of the given width to unexplored space on the right."""
    g = blank(6, 5)
    rect(g, 0.9, 0.9, 4.1, 4.1, 100)
    rect(g, 1, 1, 4, 4, 0)
    if door:
        rect(g, 4, 2.5 - door / 2, 4.1, 2.5 + door / 2, 0)
    return g


def test_closed_room_is_complete_and_a_door_is_found() -> None:
    assert frontiers(room(0), (2.0, 2.0)) == []
    f, = frontiers(room(1.0), (2.0, 2.5))
    assert f.x == pytest.approx(4.05, abs=0.1) and f.y == pytest.approx(2.5, abs=0.1)
    assert 1.9 < f.distance_m < 2.3


def test_gap_too_narrow_for_the_robot_is_ignored() -> None:
    assert frontiers(room(0.45), (2.0, 2.5)) == []


def test_unreachable_floor_and_beam_gaps_are_ignored() -> None:
    g = room(0)
    rect(g, 4.6, 1, 5.6, 4, 0)  # floor seen through a window
    g[40, 40] = g[45, 50] = g[50, 45] = -1  # single cells between two laser beams
    assert frontiers(g, (2.0, 2.0)) == []


def test_floor_under_the_robot_counts_as_free() -> None:
    g = room(1.0)
    rect(g, 1.8, 2.3, 2.2, 2.7, -1)  # too close for the LiDAR
    assert len(frontiers(g, (2.0, 2.5))) == 1


def test_driving_distance_goes_around_walls() -> None:
    g = blank(8, 6)
    rect(g, 0.9, 0.9, 7.1, 5.1, 100)
    rect(g, 1, 1, 7, 5, 0)
    rect(g, 7, 1.5, 7.1, 2.5, 0)  # door
    rect(g, 3.9, 1, 4.1, 4, 100)  # wall with a way around at the top
    f, = frontiers(g, (3.0, 2.0))
    assert 6.0 < f.distance_m < 7.2  # 4 m as the crow flies


def test_boxed_in_or_empty_map() -> None:
    g = np.full((60, 60), 100, dtype=np.int8)
    assert frontiers(g, (1.5, 1.5)) == []
    with pytest.raises(ValueError):
        find_frontiers([0, 0], 3, 3, RES, (0.0, 0.0), (0.0, 0.0), P)


def test_explores_a_whole_flat_and_finishes() -> None:
    """Three rooms and a corridor, LiDAR range 2.5 m: every reachable square metre must be seen."""
    world2d = pytest.importorskip("agv_bringup.world2d")
    w = world2d.World.from_dict({
        "walls": [[[0, 0], [8, 0], [8, 6], [0, 6], [0, 0]], [[0, 3.5], [1.2, 3.5]], [[2.2, 3.5], [5.5, 3.5]],
                  [[6.5, 3.5], [8, 3.5]], [[4, 3.5], [4, 6]], [[4, 0], [4, 1.2]], [[4, 2.2], [4, 3.5]]],
        "boxes": [[1.5, 1.2, 2.2, 1.9], [5.5, 4.5, 6.2, 5.2]]})
    g = blank(8.4, 6.4)
    off = 0.2
    angles = np.linspace(-math.pi, math.pi, 720, endpoint=False)
    pos, t = (1.0, 0.7), 0.0
    ex = Explorer()
    ex.start(t)
    nav = NavResult.NONE
    driven = 0.0
    for number in range(600):
        r = world2d.raycast(w, pos[0], pos[1], angles, 2.5)
        for d in np.arange(0.0, 2.5, RES / 2):  # what the LiDAR sees becomes free floor, its hits become walls
            on = r > d  # no echo (inf) = free up to the range limit
            g[((pos[1] + off + d * np.sin(angles[on])) / RES).astype(int),
              ((pos[0] + off + d * np.cos(angles[on])) / RES).astype(int)] = 0
        # walls last, so that a beam grazing one does not erase it
        hit = np.isfinite(r)
        g[((pos[1] + off + r[hit] * np.sin(angles[hit])) / RES).astype(int),
          ((pos[0] + off + r[hit] * np.cos(angles[hit])) / RES).astype(int)] = 100
        t += 2.0
        seen = frontiers(g, (pos[0] + off, pos[1] + off))
        out = ex.tick(t, True, nav, number, seen)
        nav = NavResult.NONE
        if isinstance(out, tuple):
            x, y = out[0] - off, out[1] - off
            driven += math.hypot(x - pos[0], y - pos[1])
            pos, nav = (x, y), NavResult.SUCCEEDED
        if not ex.active:
            break
    assert ex.phase is Phase.DONE, ex.note
    inside = g[round((off + 0.3) / RES):round((off + 5.7) / RES), round((off + 0.3) / RES):round((off + 7.7) / RES)]
    assert (inside >= 0).mean() > 0.93  # the insides of the two boxes and of the walls stay unseen
    assert driven < 40


def look(ex: Explorer, t: float, n: int, fs: list[Frontier], nav: NavResult = NavResult.ACTIVE) -> object:
    return ex.tick(t, True, nav, n, fs)


def test_prefers_near_and_large_and_switches_when_the_goal_is_explored() -> None:
    ex = Explorer()
    ex.start(0.0)
    a, b = Frontier(1.0, 0.0, 0.5, 1.0), Frontier(-1.5, 0.0, 4.0, 1.5)
    assert look(ex, 1.0, 1, [a, b], NavResult.NONE) == (-1.5, 0.0)
    assert look(ex, 2.0, 2, [a]) is None  # looks again only every few seconds
    assert look(ex, 6.0, 3, [a, b]) is None  # still worth it
    assert look(ex, 11.0, 4, [a]) == (1.0, 0.0)


def test_gives_up_on_unreachable_goals_and_stops_after_several() -> None:
    ex = Explorer()
    ex.start(0.0)
    fs = [Frontier(float(i), 0.0, 0.5, float(i)) for i in range(1, 9)]
    goals = [look(ex, 1.0, 1, fs, NavResult.NONE)]
    for n in range(2, 9):
        goals.append(look(ex, float(n), n, fs, NavResult.FAILED))
    assert goals[:5] == [(1.0, 0.0), (2.0, 0.0), (3.0, 0.0), (4.0, 0.0), (5.0, 0.0)]
    assert ex.phase is Phase.STOPPED and "by hand" in ex.note and goals[5:] == [None, None, None]


def test_time_limits() -> None:
    ex = Explorer()
    ex.start(0.0)
    assert ex.tick(50.0, False, NavResult.NONE, 0, None) is None and ex.active
    ex.tick(91.0, False, NavResult.NONE, 0, None)
    assert ex.phase is Phase.STOPPED and "in time" in ex.note
    ex.start(100.0)
    far = [Frontier(3.0, 0.0, 1.0, 3.0), Frontier(0.0, 3.0, 1.0, 3.5)]
    assert look(ex, 101.0, 1, far, NavResult.NONE) == (3.0, 0.0)
    assert look(ex, 222.0, 2, far) == "cancel"
    assert look(ex, 223.0, 3, far) == (0.0, 3.0)
    assert look(ex, 1901.0, 4, far) == "cancel" and "time limit" in ex.note


def test_needs_several_looks_before_the_map_is_complete() -> None:
    ex = Explorer()
    ex.start(0.0)
    look(ex, 1.0, 1, [], NavResult.NONE)
    look(ex, 1.1, 2, [], NavResult.NONE)  # too soon: SLAM updates its map every 2 s
    assert ex.phase is Phase.RUNNING
    look(ex, 4.0, 3, [], NavResult.NONE)
    look(ex, 7.0, 4, [], NavResult.NONE)
    assert ex.phase is Phase.DONE
