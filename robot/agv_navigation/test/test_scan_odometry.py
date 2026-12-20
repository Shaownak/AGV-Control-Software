"""Scan odometry against a raycast room: the true movement is known."""

import math

import numpy as np
import pytest

from agv_navigation.scan_odometry import Pose, ScanOdometry, between, compose

world2d = pytest.importorskip("agv_bringup.world2d")
BEAMS = 720
ROOM = {"walls": [[[0, 0], [6, 0], [6, 4.5], [0, 4.5], [0, 0]]],
        "boxes": [[2.5, 2.8, 3.4, 3.6], [4.8, 0.4, 5.5, 0.9], [0.6, 3.0, 0.7, 3.1]]}
CORRIDOR = {"walls": [[[-50, 0], [50, 0]], [[-50, 1.8], [50, 1.8]]]}


def drive(world: dict, start: Pose, steps: list[tuple[float, float]], slip: float, person: bool = False,
          ) -> tuple[ScanOdometry, Pose, int]:
    """steps: (vx, wz) commanded per 0.1 s. The robot really turns (1 - slip) of that."""
    rng = np.random.default_rng(3)
    angles = np.linspace(-math.pi, math.pi, BEAMS, endpoint=False)
    odo, true, lost = ScanOdometry(), start, 0
    for k, (vx, wz) in enumerate([(0.0, 0.0), *steps]):
        true = compose(true, (vx * 0.1, 0.0, wz * 0.1 * (1 - slip)))
        doc = dict(world)
        if person:  # somebody walks past
            x = 2.8 + 2.2 * math.sin(k * 0.02)  # up to 0.44 m/s, along the far wall
            doc["boxes"] = [*world.get("boxes", []), [x, 3.8, x + 0.3, 4.1]]
        r = world2d.raycast(world2d.World.from_dict(doc), true[0], true[1], angles + true[2], 12.0)
        r = r + rng.normal(0, 0.01, BEAMS)
        ok = np.isfinite(r) & (r > 0.2)
        pts = np.column_stack([r[ok] * np.cos(angles[ok]), r[ok] * np.sin(angles[ok])])
        lost += not odo.update(k * 0.1, pts, (vx * 0.1, 0.0, wz * 0.1))
    return odo, between(start, true), lost


def error(odo: ScanOdometry, true: Pose) -> tuple[float, float]:
    e = between(true, odo.pose)
    return math.hypot(e[0], e[1]), abs(e[2])


def test_standing_still_stays_put() -> None:
    odo, true, lost = drive(ROOM, (1.5, 1.5, 0.3), [(0.0, 0.0)] * 100, 0.0)
    dist, ang = error(odo, true)
    assert lost == 0 and dist < 0.01 and ang < 0.005


@pytest.mark.parametrize("person", [False, True])
def test_square_with_half_the_turn_lost_to_slip(person: bool) -> None:
    side, turn = [(0.15, 0.0)] * 100, [(0.0, 0.5)] * 63  # 1.5 m; commands 3.1 rad, really turns 1.6 rad
    odo, true, lost = drive(ROOM, (1.5, 1.0, 0.0), (side + turn) * 3, 0.5, person)
    dist, ang = error(odo, true)
    assert lost == 0
    assert dist < 0.08 and ang < 0.04  # 4.5 m driven, 270 degrees turned; the commands alone are wrong by 4.7 rad


def test_fastest_turn() -> None:
    odo, true, lost = drive(ROOM, (2.0, 1.5, 0.0), [(0.0, 1.0)] * 120, 0.0)
    assert lost == 0 and error(odo, true)[1] < 0.04


def test_bare_corridor_keeps_the_commanded_distance_and_the_measured_heading() -> None:
    odo, true, lost = drive(CORRIDOR, (0.0, 0.9, 0.05), [(0.15, 0.0)] * 60, 0.0)
    dist, ang = error(odo, true)
    assert lost == 0 and dist < 0.1 and ang < 0.02


def test_lost_when_nothing_is_seen_and_recovers() -> None:
    odo, _, _ = drive(ROOM, (1.5, 1.5, 0.0), [(0.0, 0.0)] * 3, 0.0)
    assert not odo.update(10.0, np.empty((0, 2)))
    odo2, _, _ = drive(ROOM, (1.5, 1.5, 0.0), [(0.0, 0.0)] * 3, 0.0)
    far = np.column_stack([np.linspace(3, 9, 200), np.full(200, 7.0)])
    assert not odo2.update(0.5, far, (0.0, 0.0, 0.0))  # a different place: not believed
    assert odo2.pose == pytest.approx((0.0, 0.0, 0.0), abs=0.01)
    assert odo2.update(0.6, far, (0.0, 0.0, 0.0))  # matches again from there
    assert not math.isnan(odo2.pose[0])


def test_duplicate_and_late_scans_are_ignored() -> None:
    odo, _, _ = drive(ROOM, (1.5, 1.5, 0.0), [(0.15, 0.0)] * 5, 0.0)
    before = odo.pose
    odo.update(0.1, np.zeros((100, 2)))
    assert odo.pose == before
