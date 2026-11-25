"""Full AGV stack in /agv_<id>/: robot description, base driver, LiDAR, localization + Nav2.

On the AGV:   ros2 launch agv_bringup agv.launch.py agv_id:=3 nav_mode:=localization map:=/data/maps/hall.yaml
Headless sim: ros2 launch agv_bringup agv.launch.py sim:=true nav_mode:=slam
  sim:=true uses the mock Mega + hub motors and sim_scan (2D raycast of worlds/hall.yaml) instead of the RPLIDAR.
"""

import os

import xacro
from ament_index_python.packages import get_package_share_directory
from launch import LaunchContext, LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

TF_REMAPS = [("/tf", "tf"), ("/tf_static", "tf_static")]
URDF_ARGS = ("track_m", "lidar_x_m", "lidar_y_m", "lidar_z_m", "lidar_yaw_rad")
LIDAR_BAUD = 256000  # RPLIDAR A2M12


def _setup(context: LaunchContext) -> list:
    bringup = get_package_share_directory("agv_bringup")
    base = get_package_share_directory("agv_base_driver")
    nav = get_package_share_directory("agv_navigation")
    agv_id = int(LaunchConfiguration("agv_id").perform(context))
    if not 1 <= agv_id <= 999:
        raise ValueError("agv_id must be in 1..999")
    ns = f"agv_{agv_id}"
    sim = LaunchConfiguration("sim").perform(context).lower() == "true"
    urdf_args = {k: LaunchConfiguration(k).perform(context) for k in URDF_ARGS}
    robot_description = xacro.process_file(os.path.join(bringup, "urdf", "agv.urdf.xacro"),
                                           mappings=urdf_args).toxml()
    base_params = LaunchConfiguration("base_params").perform(context) or os.path.join(
        base, "config", "base_driver.yaml")
    laser_pose = [float(urdf_args["lidar_x_m"]), float(urdf_args["lidar_y_m"]), float(urdf_args["lidar_yaw_rad"])]

    actions: list = [
        Node(package="robot_state_publisher", executable="robot_state_publisher", namespace=ns,
             parameters=[{"robot_description": robot_description}], remappings=TF_REMAPS, output="screen"),
        Node(package="agv_base_driver", executable="base_driver", name="base_driver", namespace=ns,
             parameters=[base_params, {"use_mock_hardware": sim, "track_m": float(urdf_args["track_m"])}],
             output="screen", respawn=True, respawn_delay=1.0),
    ]
    if sim:
        world = LaunchConfiguration("world").perform(context) or os.path.join(bringup, "worlds", "hall.yaml")
        actions.append(Node(package="agv_bringup", executable="sim_scan", name="sim_scan", namespace=ns,
                            output="screen", parameters=[{"world_file": world, "laser_pose": laser_pose}]))
    else:
        actions.append(Node(
            package="rplidar_ros", executable="rplidar_node", name="rplidar", namespace=ns, output="screen",
            parameters=[{"serial_port": LaunchConfiguration("lidar_port").perform(context),
                         "serial_baudrate": LIDAR_BAUD,
                         "frame_id": "laser",
                         "angle_compensate": True,
                         "scan_mode": "Sensitivity"}],
            respawn=True, respawn_delay=2.0))
    actions.append(IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(nav, "launch", "navigation.launch.py")),
        launch_arguments={"agv_id": str(agv_id),
                          "mode": LaunchConfiguration("nav_mode").perform(context),
                          "map": LaunchConfiguration("map").perform(context)}.items()))
    return actions


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription([
        DeclareLaunchArgument("agv_id", default_value="1"),
        DeclareLaunchArgument("sim", default_value="false", description="mock hardware + simulated LiDAR"),
        DeclareLaunchArgument("world", default_value="", description="sim world YAML (default worlds/hall.yaml)"),
        DeclareLaunchArgument("nav_mode", default_value="localization",
                              description="slam | localization | odom_only"),
        DeclareLaunchArgument("map", default_value="", description="map YAML for nav_mode:=localization"),
        DeclareLaunchArgument("base_params", default_value="", description="base driver params file (per robot)"),
        DeclareLaunchArgument("lidar_port", default_value="/dev/agv_lidar", description="udev symlink (deploy/pi)"),
        # Mounting. TODO(hardware): measure per robot; track_m must match the base driver.
        DeclareLaunchArgument("track_m", default_value="0.40"),
        DeclareLaunchArgument("lidar_x_m", default_value="0.0"),
        DeclareLaunchArgument("lidar_y_m", default_value="0.0"),
        DeclareLaunchArgument("lidar_z_m", default_value="0.32"),
        DeclareLaunchArgument("lidar_yaw_rad", default_value="3.14159265"),
        OpaqueFunction(function=_setup),
    ])
