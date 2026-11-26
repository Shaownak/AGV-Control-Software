"""Gazebo Harmonic simulation of one AGV running the full robot stack (base driver, navigation, agent).

  ros2 launch agv_gazebo gazebo.launch.py                          # headless server + full stack + agent
  ros2 launch agv_gazebo gazebo.launch.py zenoh_listen:=tcp/0.0.0.0:7448 data_dir:=/tmp/agv1

Gazebo simulates the chassis physics, the steering and wheel joints and the LiDAR; the base driver runs its normal
code with hardware:=gazebo (simulated Mega safety chain, joint commands over ros_gz_bridge). Everything uses the
simulation clock (/clock). The Gazebo GUI is optional (gui:=true needs a display; the FCS UI shows the AGV anyway).
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchContext, LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    ExecuteProcess,
    IncludeLaunchDescription,
    OpaqueFunction,
    SetEnvironmentVariable,
)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

PASS_THROUGH = ("nav_mode", "data_dir", "zenoh_listen", "zenoh_connect", "zenoh_multicast", "agent", "video_host",
                "traffic_mode")


def _setup(context: LaunchContext) -> list:
    share = get_package_share_directory("agv_gazebo")
    world = LaunchConfiguration("world").perform(context) or os.path.join(share, "worlds", "hall.sdf")
    models = os.path.join(share, "models")
    resource = os.pathsep.join(p for p in (os.environ.get("GZ_SIM_RESOURCE_PATH", ""), models) if p)
    gz_args = ["gz", "sim", "-r", "-v", "2", world]
    if LaunchConfiguration("gui").perform(context).lower() != "true":
        gz_args[2:2] = ["-s", "--headless-rendering"]  # server only, offscreen rendering for the GPU LiDAR
    actions: list = [
        SetEnvironmentVariable("GZ_SIM_RESOURCE_PATH", resource),
        ExecuteProcess(cmd=gz_args, output="screen"),
        Node(package="ros_gz_bridge", executable="parameter_bridge", name="gz_bridge", output="screen",
             parameters=[{"config_file": os.path.join(share, "config", "bridge.yaml"), "use_sim_time": True}]),
    ]
    args = {k: LaunchConfiguration(k).perform(context) for k in PASS_THROUGH}
    args = {k: v for k, v in args.items() if v != ""}
    args.update({"gazebo": "true", "agv_id": "1"})
    actions.append(IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(get_package_share_directory("agv_bringup"), "launch", "agv.launch.py")),
        launch_arguments=args.items()))
    return actions


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription([
        DeclareLaunchArgument("world", default_value="", description="SDF world (default worlds/hall.sdf)"),
        DeclareLaunchArgument("gui", default_value="false", description="also start the Gazebo GUI (needs a display)"),
        DeclareLaunchArgument("agent", default_value="true"),
        DeclareLaunchArgument("nav_mode", default_value="auto"),
        DeclareLaunchArgument("data_dir", default_value="/data"),
        DeclareLaunchArgument("zenoh_listen", default_value=""),
        DeclareLaunchArgument("zenoh_connect", default_value=""),
        DeclareLaunchArgument("zenoh_multicast", default_value="true"),
        DeclareLaunchArgument("video_host", default_value=""),
        DeclareLaunchArgument("traffic_mode", default_value="solo", description="Gazebo serves one AGV"),
        OpaqueFunction(function=_setup),
    ])
