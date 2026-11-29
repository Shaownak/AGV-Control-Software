import math

import numpy as np

from agv_bringup.world2d import World, raycast


def test_dock_adds_marker_plate_and_contact_area() -> None:
    w = World.from_dict({"walls": [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]],
                         "docks": [[4.0, 5.0, math.pi / 2]], "dock_marker_distance_m": 0.7})
    assert len(w.segments) == 5  # 4 walls + the plate
    d = raycast(w, 4.0, 5.0, np.array([math.pi / 2]), 12.0)
    assert abs(d[0] - 0.7) < 1e-6  # the plate is seen 0.7 m ahead of the docked base
    assert w.dock_contact(4.03, 5.0, math.pi / 2) == 0
    assert w.dock_contact(4.0, 5.1, math.pi / 2) == -1  # too far
    assert w.dock_contact(4.0, 5.0, math.pi / 2 + 0.3) == -1  # wrong heading
