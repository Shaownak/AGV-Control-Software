import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from agv_gazebo.world_gen import world_sdf

PKG = Path(__file__).resolve().parents[1]
# The 2D world is the single source; its path differs between the repo (sim/gazebo) and the container (/ws/src).
CANDIDATES = [PKG.parents[1] / "robot/agv_bringup/worlds/hall.yaml", PKG.parent / "robot/agv_bringup/worlds/hall.yaml"]


def _hall() -> dict:  # type: ignore[type-arg]
    path = next(p for p in CANDIDATES if p.exists())
    return yaml.safe_load(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_committed_world_is_up_to_date() -> None:
    committed = (PKG / "worlds/hall.sdf").read_text(encoding="utf-8")
    assert committed == world_sdf(_hall()), "regenerate: python -m agv_gazebo.world_gen <hall.yaml> worlds/hall.sdf"


def test_world_contents() -> None:
    root = ET.fromstring(world_sdf(_hall()))
    names = [m.get("name") for m in root.iter("model")]
    assert sum(n.startswith("wall_") for n in names) == 5 and sum(n.startswith("box_") for n in names) == 6
    inc = root.find("./world/include")
    assert inc is not None and inc.findtext("uri") == "model://fcs_agv" and inc.findtext("pose") == "3.0 3.0 0 0 0 0.0"


def test_model_matches_robot_description() -> None:
    model = ET.parse(PKG / "models/fcs_agv/model.sdf").getroot()
    joints = {j.get("name"): j for j in model.iter("joint")}
    assert {"steer_left_joint", "steer_right_joint", "wheel_left_joint", "wheel_right_joint"} <= set(joints)
    links = {link.get("name"): link.findtext("pose") for link in model.iter("link")}
    assert links["steer_left"].split()[1] == "0.20" and links["steer_right"].split()[1] == "-0.20"  # track 0.40
    sensor = next(model.iter("sensor"))
    assert sensor.findtext("gz_frame_id") == "laser" and sensor.findtext("topic") == "/agv_01/scan"
    bridge = yaml.safe_load((PKG / "config/bridge.yaml").read_text())
    topics = {b["gz_topic_name"] for b in bridge}
    for plugin in model.iter("plugin"):
        topic = plugin.findtext("topic") or plugin.findtext("odom_topic")
        if topic:
            assert topic in topics, f"{topic} not bridged"
