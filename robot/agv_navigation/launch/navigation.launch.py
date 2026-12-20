"""Localization + navigation for one AGV in /agv_<id>/ (TF namespaced as /agv_<id>/tf).

  ros2 launch agv_navigation navigation.launch.py agv_id:=1 mode:=slam
  ros2 launch agv_navigation navigation.launch.py agv_id:=1 mode:=localization map:=/data/maps/hall.yaml

mode: slam         -> EKF + slam_toolbox (map -> odom) + Nav2
      localization -> EKF + map_server + AMCL + Nav2
      odom_only    -> EKF only (bench tests, manual driving)
nav2:=false leaves Nav2 out (mapping / localization while driving by hand, e.g. the skid-steer test bot).
profile:=testbot lays config/nav2_testbot.yaml over nav2.yaml (differential drive, slow, LiDAR only, no docking).
scan_odometry:=true measures movement with the LiDAR instead of wheels and IMU (config/ekf_scan.yaml).
"""

import os
import tempfile

from ament_index_python.packages import get_package_share_directory
from launch import LaunchContext, LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

from agv_navigation.params import (
    agv_namespace,
    body_overlay,
    merge_params,
    namespaced_params,
    node_params,
    with_goal_checker,
    zone_points,
)

NAV_NODES = ["controller_server", "smoother_server", "planner_server", "behavior_server",
             "velocity_smoother", "collision_monitor", "bt_navigator", "waypoint_follower", "docking_server"]
LOCALIZATION_NODES = ["map_server", "amcl"]
SLAM_NODES = ["slam_toolbox"]
TF_REMAPS = [("/tf", "tf"), ("/tf_static", "tf_static")]
MODES = ("slam", "localization", "odom_only")
PROFILES = ("agv", "testbot")
GOAL_CHECKER = "general_goal_checker"  # nav2.yaml controller_server
TREES = {"default_nav_to_pose_bt_xml": "navigate_to_pose_w_replanning_and_recovery.xml",
         "default_nav_through_poses_bt_xml": "navigate_through_poses_w_replanning_and_recovery.xml"}


def _read(share: str, name: str) -> str:
    with open(os.path.join(share, "config", name), encoding="utf-8") as f:
        return f.read()


def _temp_file(prefix: str, suffix: str, text: str) -> str:
    fd, path = tempfile.mkstemp(prefix=prefix, suffix=suffix)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def _behaviour_trees(ns: str) -> dict[str, str]:
    folder = os.path.join(get_package_share_directory("nav2_bt_navigator"), "behavior_trees")
    out = {}
    for param, name in TREES.items():
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            out[param] = _temp_file(f"{ns}_bt_", ".xml", with_goal_checker(f.read(), GOAL_CHECKER))
    return out


def _params_file(share: str, name: str, ns: str, overrides: dict | None = None, overlay: str = "") -> str:
    text = _read(share, name)
    if overlay:
        text = merge_params(text, _read(share, overlay))
    text = namespaced_params(text, ns, overrides)
    return _temp_file(f"{ns}_{name.removesuffix('.yaml')}_", ".yaml", text)


def _setup(context: LaunchContext) -> list:
    share = get_package_share_directory("agv_navigation")
    ns = agv_namespace(int(LaunchConfiguration("agv_id").perform(context)))
    mode = LaunchConfiguration("mode").perform(context)
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    sim = LaunchConfiguration("use_sim_time").perform(context).lower() == "true"
    autostart = LaunchConfiguration("autostart").perform(context).lower() == "true"
    log_level = LaunchConfiguration("log_level").perform(context)
    common = {"use_sim_time": sim}
    args = ["--ros-args", "--log-level", log_level]

    def node(package: str, executable: str, name: str, params: list, remaps: list | None = None,
             respawn: bool = False) -> Node:
        # Lifecycle nodes are not respawned: a restarted node comes back unconfigured, and the lifecycle
        # manager's bond reports the failure instead (the agent raises an alarm).
        return Node(package=package, executable=executable, name=name, namespace=ns, output="screen",
                    parameters=[*params, common], remappings=TF_REMAPS + (remaps or []), arguments=args,
                    respawn=respawn, respawn_delay=2.0)

    profile = LaunchConfiguration("profile").perform(context)
    if profile not in PROFILES:
        raise ValueError(f"profile must be one of {PROFILES}, got {profile!r}")
    scan_odometry = LaunchConfiguration("scan_odometry").perform(context).lower() == "true"
    ekf = _params_file(share, "ekf.yaml", ns, overlay="ekf_scan.yaml" if scan_odometry else "")
    actions: list = [node("robot_localization", "ekf_node", "ekf_filter_node", [ekf], respawn=True)]
    if scan_odometry:
        actions.append(node("agv_navigation", "scan_odometry", "scan_odometry", [], respawn=True))
    if mode == "odom_only":
        return actions

    map_yaml = LaunchConfiguration("map").perform(context)
    nav2 = LaunchConfiguration("nav2").perform(context).lower() == "true"
    overrides: dict = {"map_server": {"yaml_filename": map_yaml}} if mode == "localization" else {}
    if nav2:
        overrides["bt_navigator"] = _behaviour_trees(ns)
    overlay = ""
    if profile == "testbot":
        overlay = "nav2_testbot.yaml"
        size = [float(LaunchConfiguration(k).perform(context)) for k in ("body_length_m", "body_width_m")]
        overrides |= body_overlay(*size)
        monitor = node_params(merge_params(_read(share, "nav2.yaml"), _read(share, overlay)), "collision_monitor")
        overrides["collision_monitor"] = {k: {**monitor[k], "points": v} for k, v in zone_points(*size).items()}
    nav = _params_file(share, "nav2.yaml", ns, overrides, overlay)

    if mode == "slam":
        # slam_toolbox is a lifecycle node in Jazzy: it stays unconfigured unless a manager activates it.
        slam = _params_file(share, "slam_toolbox.yaml", ns)
        actions += [
            node("slam_toolbox", "async_slam_toolbox_node", "slam_toolbox", [slam, {"use_lifecycle_manager": True}]),
            node("nav2_lifecycle_manager", "lifecycle_manager", "lifecycle_manager_slam",
                 [{"autostart": autostart, "node_names": SLAM_NODES}]),
        ]
    else:
        if not map_yaml:
            raise ValueError("mode:=localization needs map:=<map.yaml>")
        actions += [
            node("nav2_map_server", "map_server", "map_server", [nav]),
            node("nav2_amcl", "amcl", "amcl", [nav]),
            node("nav2_lifecycle_manager", "lifecycle_manager", "lifecycle_manager_localization",
                 [{"autostart": autostart, "node_names": LOCALIZATION_NODES}]),
        ]

    if not nav2:
        return actions
    nav_cmd = [("cmd_vel", "cmd_vel_nav")]
    actions += [
        node("nav2_controller", "controller_server", "controller_server", [nav], nav_cmd),
        node("nav2_smoother", "smoother_server", "smoother_server", [nav]),
        node("nav2_planner", "planner_server", "planner_server", [nav]),
        node("nav2_behaviors", "behavior_server", "behavior_server", [nav], nav_cmd),
        node("nav2_velocity_smoother", "velocity_smoother", "velocity_smoother", [nav], nav_cmd),
        node("nav2_collision_monitor", "collision_monitor", "collision_monitor", [nav]),
        node("nav2_bt_navigator", "bt_navigator", "bt_navigator", [nav]),
        node("nav2_waypoint_follower", "waypoint_follower", "waypoint_follower", [nav]),
    ]
    nodes = list(NAV_NODES)
    if profile == "testbot":
        nodes.remove("docking_server")  # no dock
    else:
        actions += [
            # Docking (P3.4): its cmd_vel goes through the velocity smoother and the collision monitor like Nav2's.
            node("opennav_docking", "opennav_docking", "docking_server", [nav],
                 [*nav_cmd, ("battery_state", "battery")]),
            node("agv_navigation", "dock_marker", "dock_marker", [], respawn=True),
        ]
    actions.append(node("nav2_lifecycle_manager", "lifecycle_manager", "lifecycle_manager_navigation",
                        [{"autostart": autostart, "node_names": nodes, "bond_timeout": 8.0}]))
    return actions


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription([
        DeclareLaunchArgument("agv_id", default_value="1", description="AGV number (namespace /agv_<id>)"),
        DeclareLaunchArgument("mode", default_value="localization", description="slam | localization | odom_only"),
        DeclareLaunchArgument("map", default_value="", description="map YAML for mode:=localization"),
        DeclareLaunchArgument("nav2", default_value="true", description="false = no autonomous driving"),
        DeclareLaunchArgument("profile", default_value="agv", description="agv | testbot (nav2_testbot.yaml)"),
        DeclareLaunchArgument("scan_odometry", default_value="false", description="movement from LiDAR scans"),
        DeclareLaunchArgument("body_length_m", default_value="0.40", description="profile:=testbot: body, x"),
        DeclareLaunchArgument("body_width_m", default_value="0.32", description="profile:=testbot: body, y"),
        DeclareLaunchArgument("use_sim_time", default_value="false"),
        DeclareLaunchArgument("autostart", default_value="true"),
        DeclareLaunchArgument("log_level", default_value="info"),
        OpaqueFunction(function=_setup),
    ])
