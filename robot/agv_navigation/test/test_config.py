"""Static checks of the navigation configs: they parse, stay within the safety limits, and namespace correctly."""

import ast
from pathlib import Path

import pytest
import yaml
from fleet_api.limits import SafetyLimits

from agv_navigation.params import (
    PLACEHOLDER,
    agv_namespace,
    body_overlay,
    merge_params,
    namespaced_params,
    node_params,
    with_goal_checker,
    zone_points,
)

PKG = Path(__file__).resolve().parents[1]
CONFIG = PKG / "config"
LIM = SafetyLimits()
TESTBOT_SPEED_M_S = 0.15
NAV = (CONFIG / "nav2.yaml").read_text()


def _launch_list(name: str) -> list[str]:
    tree = ast.parse((PKG / "launch" / "navigation.launch.py").read_text())
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
            return list(ast.literal_eval(n.value))
    raise AssertionError(name)


@pytest.mark.parametrize("name", ["nav2.yaml", "ekf.yaml", "slam_toolbox.yaml"])
def test_configs_parse(name: str) -> None:
    doc = yaml.safe_load((CONFIG / name).read_text().replace(PLACEHOLDER, ""))
    assert isinstance(doc, dict) and doc


def test_mppi_omni_within_limits() -> None:
    mppi = node_params(NAV, "controller_server")["FollowPath"]
    assert mppi["plugin"] == "nav2_mppi_controller::MPPIController"
    assert mppi["motion_model"] == "Omni"
    assert mppi["vx_max"] <= LIM.max_speed_m_s and mppi["vy_max"] <= LIM.max_speed_m_s
    assert abs(mppi["vx_min"]) <= LIM.max_speed_m_s
    assert mppi["wz_max"] <= LIM.max_yaw_rate_rad_s
    for key in ("ax_max", "ay_max"):
        assert mppi[key] <= LIM.max_accel_m_s2
    for key in ("ax_min", "ay_min"):
        assert abs(mppi[key]) <= LIM.max_accel_m_s2


def test_velocity_smoother_within_limits() -> None:
    vs = node_params(NAV, "velocity_smoother")
    assert vs["max_velocity"][0] <= LIM.max_speed_m_s and vs["max_velocity"][1] <= LIM.max_speed_m_s
    assert vs["max_velocity"][2] <= LIM.max_yaw_rate_rad_s
    assert all(abs(v) <= LIM.max_speed_m_s for v in vs["min_velocity"][:2])
    assert all(a <= LIM.max_accel_m_s2 for a in vs["max_accel"][:2])
    assert all(abs(a) <= LIM.max_accel_m_s2 for a in vs["max_decel"][:2])
    assert vs["velocity_timeout"] <= LIM.cmd_timeout_auto_s
    assert vs["scale_velocities"] is True


def test_behaviors_and_amcl_holonomic() -> None:
    assert node_params(NAV, "behavior_server")["max_rotational_vel"] <= LIM.max_yaw_rate_rad_s
    assert node_params(NAV, "amcl")["robot_model_type"] == "nav2_amcl::OmniMotionModel"


def test_cmd_vel_chain_ends_at_base_driver() -> None:
    cm = node_params(NAV, "collision_monitor")
    assert cm["cmd_vel_in_topic"] == "cmd_vel_smoothed" and cm["cmd_vel_out_topic"] == "cmd_vel"
    assert {p for p in cm["polygons"] if cm[p]["action_type"] == "stop"}
    assert "scan" in cm["observation_sources"]
    assert sum(cm[s]["type"] == "range" for s in cm["observation_sources"]) == 8


def test_footprints_match_chassis() -> None:
    expected = [[0.30, 0.225], [0.30, -0.225], [-0.30, -0.225], [-0.30, 0.225]]
    for costmap in ("local_costmap/local_costmap", "global_costmap/global_costmap"):
        assert yaml.safe_load(node_params(NAV, costmap)["footprint"]) == expected


def test_sonar_range_layer_has_all_eight() -> None:
    layer = node_params(NAV, "local_costmap/local_costmap")["sonar_layer"]
    assert layer["plugin"] == "nav2_costmap_2d::RangeSensorLayer"
    assert layer["topics"] == [f"/sonar/range_{i}" for i in range(8)]  # placeholder removed (no namespace)


def test_lifecycle_lists_match_config() -> None:
    doc = yaml.safe_load(NAV.replace(PLACEHOLDER, ""))
    for name in _launch_list("NAV_NODES") + _launch_list("LOCALIZATION_NODES"):
        assert name in doc, name
    slam = yaml.safe_load((CONFIG / "slam_toolbox.yaml").read_text())
    assert _launch_list("SLAM_NODES") == list(slam)


def test_namespacing() -> None:
    out = yaml.safe_load(namespaced_params(NAV, "agv_7", {"map_server": {"yaml_filename": "/m.yaml"}}))
    ns = out["agv_7"]
    assert ns["map_server"]["ros__parameters"]["yaml_filename"] == "/m.yaml"
    scan = ns["local_costmap"]["local_costmap"]["ros__parameters"]["obstacle_layer"]["scan"]
    assert scan["topic"] == "/agv_7/scan"
    assert PLACEHOLDER not in namespaced_params(NAV, "agv_7")
    assert agv_namespace(12) == "agv_12" and agv_namespace(7) == "agv_07"
    with pytest.raises(ValueError):
        agv_namespace(0)
    with pytest.raises(ValueError):
        namespaced_params(NAV, "bad ns")
    with pytest.raises(KeyError):
        namespaced_params(NAV, "agv_1", {"no_such_node": {}})


def test_ekf_fuses_odom_and_gyro_in_2d() -> None:
    ekf = node_params((CONFIG / "ekf.yaml").read_text(), "ekf_filter_node")
    assert ekf["two_d_mode"] and ekf["world_frame"] == "odom" and ekf["publish_tf"]
    assert ekf["odom0_config"][6:8] == [True, True] and ekf["odom0_config"][11]
    assert ekf["imu0_config"][11] and not any(ekf["imu0_config"][:11])


def test_slam_resolution_matches_map_format() -> None:
    slam = node_params((CONFIG / "slam_toolbox.yaml").read_text(), "slam_toolbox")
    assert slam["resolution"] == 0.05 and slam["base_frame"] == "base_link" and slam["mode"] == "mapping"
    ns = yaml.safe_load(namespaced_params((CONFIG / "slam_toolbox.yaml").read_text(), "agv_3"))
    assert ns["agv_3"]["slam_toolbox"]["ros__parameters"]["map_name"] == "/agv_3/map"


def test_docking_matches_route_and_dock_geometry() -> None:
    """Docking server staging offset = agv_route's staging distance; the marker plate stays beyond the sonar stop
    distance and the collision-monitor stop zone (else the AGV would stop itself while docking)."""
    route_params = pytest.importorskip("agv_route.params")
    doc = yaml.safe_load(NAV.replace(PLACEHOLDER, ""))
    dock = doc["docking_server"]["ros__parameters"]
    plugin = dock[dock["dock_plugins"][0]]
    rp = route_params.RouteParams()
    assert plugin["staging_x_offset"] == pytest.approx(-rp.dock_staging_m)
    assert plugin["use_external_detection_pose"] and plugin["use_battery_status"]
    assert dock["controller"]["v_linear_max"] <= rp.dock_speed_m_s <= LIM.max_speed_m_s
    marker_m = -plugin["external_detection_translation_x"]
    sonar_front_m, sonar_stop_m = 0.30, 0.25  # URDF front sonar x, Mega default sonar_stop_mm
    stop_zone = yaml.safe_load(doc["collision_monitor"]["ros__parameters"]["StopZone"]["points"])
    assert marker_m > sonar_front_m + sonar_stop_m and marker_m > max(p[0] for p in stop_zone)


@pytest.fixture(scope="module")
def testbot() -> str:
    return merge_params(NAV, (CONFIG / "nav2_testbot.yaml").read_text())


def test_testbot_is_slow_and_never_drives_sideways(testbot: str) -> None:
    ctrl = node_params(testbot, "controller_server")["FollowPath"]
    assert "RegulatedPurePursuit" in ctrl["plugin"] and "critics" not in ctrl and "vx_max" not in ctrl
    assert ctrl["desired_linear_vel"] <= TESTBOT_SPEED_M_S and not ctrl["allow_reversing"]
    vs = node_params(testbot, "velocity_smoother")
    assert vs["max_velocity"][0] <= TESTBOT_SPEED_M_S and abs(vs["min_velocity"][0]) <= TESTBOT_SPEED_M_S
    assert vs["max_velocity"][1] == vs["min_velocity"][1] == 0.0
    assert vs["max_velocity"][2] <= LIM.max_yaw_rate_rad_s
    assert all(a <= LIM.max_accel_m_s2 for a in vs["max_accel"][:2])
    assert node_params(testbot, "amcl")["robot_model_type"] == "nav2_amcl::DifferentialMotionModel"
    assert node_params(testbot, "planner_server")["GridBased"]["allow_unknown"] is False


def test_testbot_watches_the_lidar_only(testbot: str) -> None:
    assert "sonar" not in testbot and "docking_server" not in testbot
    cm = node_params(testbot, "collision_monitor")
    assert cm["observation_sources"] == ["scan"] and 0 < cm["source_timeout"] <= 1.0
    assert {cm[p]["action_type"] for p in cm["polygons"]} == {"stop", "slowdown", "approach"}
    # A silent LiDAR: at most this far until the monitor stops the robot.
    assert cm["source_timeout"] * TESTBOT_SPEED_M_S < 0.1


def test_body_size_sets_footprint_and_zones() -> None:
    over = body_overlay(0.40, 0.32)
    assert yaml.safe_load(over["local_costmap/local_costmap"]["footprint"])[0] == [0.2, 0.16]
    zones = {k: yaml.safe_load(v) for k, v in zone_points(0.40, 0.32).items()}
    assert zones["StopZone"][0] == [0.25, 0.21] and zones["SlowZone"][0][0] > zones["StopZone"][0][0]
    with pytest.raises(ValueError):
        body_overlay(40, 32)  # centimetres


def test_scan_odometry_replaces_wheels_and_imu() -> None:
    ekf = node_params(merge_params((CONFIG / "ekf.yaml").read_text(), (CONFIG / "ekf_scan.yaml").read_text()),
                      "ekf_filter_node")
    assert ekf["odom0"] == "odom_scan" and not any(k.startswith("imu0") for k in ekf)
    assert ekf["odom0_config"][0] and ekf["odom0_config"][5] and ekf["publish_tf"]


def test_merge_refuses_to_remove_what_is_not_there() -> None:
    with pytest.raises(KeyError):
        merge_params("a: {b: 1}", "a: {c: null}")
    with pytest.raises(ValueError):
        merge_params("a: {b: 1}", "")


def test_free_goals_name_their_goal_checker() -> None:
    """Two goal checkers are configured: a behaviour tree that names none makes every goto_pose fail."""
    tree = '<RecoveryNode name="FollowPath"><FollowPath path="{path}" controller_id="{selected_controller}"/>'
    name = next(ast.literal_eval(n.value) for n in ast.walk(
        ast.parse((PKG / "launch" / "navigation.launch.py").read_text()))
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "GOAL_CHECKER")
    assert name in node_params(NAV, "controller_server")["goal_checker_plugins"]
    assert f'<FollowPath goal_checker_id="{name}" path="{{path}}"' in with_goal_checker(tree, name)
    with pytest.raises(ValueError):
        with_goal_checker(with_goal_checker(tree, name), name)
