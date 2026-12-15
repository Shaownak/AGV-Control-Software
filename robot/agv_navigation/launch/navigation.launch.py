"""Localization + navigation for one AGV in /agv_<id>/ (TF namespaced as /agv_<id>/tf).

  ros2 launch agv_navigation navigation.launch.py agv_id:=1 mode:=slam
  ros2 launch agv_navigation navigation.launch.py agv_id:=1 mode:=localization map:=/data/maps/hall.yaml

mode: slam         -> EKF + slam_toolbox (map -> odom) + Nav2
      localization -> EKF + map_server + AMCL + Nav2
      odom_only    -> EKF only (bench tests, manual driving)
nav2:=false leaves Nav2 out (mapping / localization while driving by hand, e.g. the skid-steer test bot).
"""

import os
import tempfile

from ament_index_python.packages import get_package_share_directory
from launch import LaunchContext, LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

from agv_navigation.params import agv_namespace, namespaced_params

NAV_NODES = ["controller_server", "smoother_server", "planner_server", "behavior_server",
             "velocity_smoother", "collision_monitor", "bt_navigator", "waypoint_follower", "docking_server"]
LOCALIZATION_NODES = ["map_server", "amcl"]
SLAM_NODES = ["slam_toolbox"]
TF_REMAPS = [("/tf", "tf"), ("/tf_static", "tf_static")]
MODES = ("slam", "localization", "odom_only")


def _params_file(share: str, name: str, ns: str, overrides: dict | None = None) -> str:
    with open(os.path.join(share, "config", name), encoding="utf-8") as f:
        text = namespaced_params(f.read(), ns, overrides)
    fd, path = tempfile.mkstemp(prefix=f"{ns}_{name.removesuffix('.yaml')}_", suffix=".yaml")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return path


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

    ekf = _params_file(share, "ekf.yaml", ns)
    actions: list = [node("robot_localization", "ekf_node", "ekf_filter_node", [ekf], respawn=True)]
    if mode == "odom_only":
        return actions

    map_yaml = LaunchConfiguration("map").perform(context)
    nav2 = LaunchConfiguration("nav2").perform(context).lower() == "true"
    overrides = {"map_server": {"yaml_filename": map_yaml}} if mode == "localization" else None
    nav = _params_file(share, "nav2.yaml", ns, overrides)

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
        # Docking (P3.4): its cmd_vel goes through the velocity smoother and the collision monitor like Nav2's.
        node("opennav_docking", "opennav_docking", "docking_server", [nav],
             [*nav_cmd, ("battery_state", "battery")]),
        node("agv_navigation", "dock_marker", "dock_marker", [], respawn=True),
        node("nav2_lifecycle_manager", "lifecycle_manager", "lifecycle_manager_navigation",
             [{"autostart": autostart, "node_names": NAV_NODES, "bond_timeout": 8.0}]),
    ]
    return actions


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription([
        DeclareLaunchArgument("agv_id", default_value="1", description="AGV number (namespace /agv_<id>)"),
        DeclareLaunchArgument("mode", default_value="localization", description="slam | localization | odom_only"),
        DeclareLaunchArgument("map", default_value="", description="map YAML for mode:=localization"),
        DeclareLaunchArgument("nav2", default_value="true", description="false = no autonomous driving"),
        DeclareLaunchArgument("use_sim_time", default_value="false"),
        DeclareLaunchArgument("autostart", default_value="true"),
        DeclareLaunchArgument("log_level", default_value="info"),
        OpaqueFunction(function=_setup),
    ])
