import math
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from agv_bringup.world2d import World, compose, raycast

PKG = Path(__file__).resolve().parents[1]


def test_hall_world_loads() -> None:
    w = World.load(PKG / "worlds" / "hall.yaml")
    assert w.name == "hall" and len(w.segments) == 4 + 1 + 6 * 4 + 1  # + the dock marker plate
    assert w.start_pose == (3.0, 3.0, 0.0)


def test_raycast_box_room() -> None:
    w = World.from_dict({"walls": [[[0, 0], [10, 0], [10, 6], [0, 6], [0, 0]]]})
    angles = np.array([0.0, math.pi / 2, math.pi, -math.pi / 2, math.atan2(4, 6)])
    d = raycast(w, 4.0, 2.0, angles, 12.0)
    assert d[:4] == pytest.approx([6.0, 4.0, 4.0, 2.0])
    assert d[4] == pytest.approx(math.hypot(6, 4))  # exactly into the corner
    assert np.isinf(raycast(w, 4.0, 2.0, np.array([0.0]), 5.0))[0]  # beyond max range


def test_raycast_hits_nearest_obstacle() -> None:
    w = World.from_dict({"walls": [[[0, -5], [0, 5]]], "boxes": [[-3, -1, -2, 1]]})
    d = raycast(w, 1.0, 0.0, np.array([math.pi]), 12.0)
    assert d[0] == pytest.approx(1.0)  # wall at x = 0 is before the box at x = -2
    d = raycast(w, -1.0, 0.0, np.array([math.pi, 0.0]), 12.0)
    assert d == pytest.approx([1.0, 1.0])


def test_compose_and_bad_worlds() -> None:
    x, y, yaw = compose((1.0, 2.0, math.pi / 2), (1.0, 0.0, 0.1))
    assert (x, y, yaw) == pytest.approx((1.0, 3.0, math.pi / 2 + 0.1))
    with pytest.raises(ValueError):
        World.from_dict({})
    with pytest.raises(ValueError):
        World.from_dict({"boxes": [[2, 2, 1, 1]]})


def _urdf_without_xacro() -> ET.Element:
    """Parse the xacro file as XML (no expansion) to check structure without ROS installed."""
    return ET.parse(PKG / "urdf" / "agv.urdf.xacro").getroot()


def test_urdf_has_required_frames() -> None:
    root = _urdf_without_xacro()
    links = {e.get("name") for e in root.iter("link")}
    assert {"base_link", "laser", "imu_link", "chassis_link"} <= links
    xacro_ns = "{http://www.ros.org/wiki/xacro}"
    sonars = [e for e in root.iter(f"{xacro_ns}sonar")]
    assert sorted(int(e.get("i", "-1")) for e in sonars) == list(range(8))
    assert {e.get("name") for e in root.iter(f"{xacro_ns}camera")} == {"front", "rear"}


def test_urdf_sonar_yaws_match_mega_defaults() -> None:
    from agv_base_driver import mega_config  # sonar_angle_cdeg_0..7 defaults: 0, 45, ... 315 deg

    xacro_ns = "{http://www.ros.org/wiki/xacro}"
    expr = {e.get("i"): e.get("yaw", "") for e in _urdf_without_xacro().iter(f"{xacro_ns}sonar")}
    env = {"pi": math.pi}
    for i in range(8):
        yaw = eval(expr[str(i)].strip("${}"), env)  # trusted repo file, simple arithmetic only
        deg = mega_config.BY_NAME[f"sonar_angle_cdeg_{i}"].default / 100.0
        assert math.isclose(math.degrees(yaw) % 360.0, deg, abs_tol=1e-6), i


def test_rasterize_marks_walls_and_seed_stores_map(tmp_path: Path) -> None:
    from fleet_api.models import ConfigKind

    from agv_agent.config_store import ConfigStore
    from agv_bringup.seed_sim import seed
    from agv_bringup.world2d import rasterize

    w = World.from_dict({"walls": [[[0, 0], [2, 0], [2, 1], [0, 1], [0, 0]]]})
    width, height, ox, oy, data = rasterize(w, resolution_m=0.1, margin_m=0.5)
    assert (width, height) == (30, 20) and (ox, oy) == (-0.5, -0.5)
    assert data[5 * width + 15] == 100  # wall y=0 at row 5, x=1.0 at column 15
    assert data[10 * width + 15] == 0  # inside the room: free
    msg = seed(tmp_path, PKG / "worlds" / "hall.yaml", "hall", (3.0, 5.0, 0.0))
    assert msg.startswith("seeded")
    store = ConfigStore(tmp_path / "config")
    assert store.active_id(ConfigKind.MAP) == "hall"
    assert "kept" in seed(tmp_path, PKG / "worlds" / "hall.yaml", "hall", (0.0, 0.0, 0.0))  # restart keeps data
    assert '"y": 5.0' in (tmp_path / "state" / "last_pose.json").read_text()
