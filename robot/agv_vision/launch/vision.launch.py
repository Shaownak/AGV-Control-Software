"""Cameras + detection + on-demand video for one AGV: ros2 launch agv_vision vision.launch.py agv_id:=3 mock:=false"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchContext, LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

from agv_navigation.params import agv_namespace


def _setup(context: LaunchContext) -> list:
    share = get_package_share_directory("agv_vision")
    agv_id = int(LaunchConfiguration("agv_id").perform(context))
    mock = LaunchConfiguration("mock").perform(context).lower() == "true"
    params: dict = {"agv_id": agv_id, "mock": mock}
    for key in ("detector", "hailo_model", "cpu_model"):
        value = LaunchConfiguration(key).perform(context)
        if value:
            params[key] = value
    for key in ("cameras", "devices"):  # comma separated; empty = node defaults (the AGV's two C260)
        items = [v.strip() for v in LaunchConfiguration(key).perform(context).split(",") if v.strip()]
        if items:
            params[key] = items
    for key in ("width", "height"):
        value = LaunchConfiguration(key).perform(context)
        if value:
            params[key] = int(value)
    actions: list = []
    if LaunchConfiguration("mediamtx").perform(context).lower() == "true":
        actions.append(ExecuteProcess(cmd=["mediamtx", os.path.join(share, "config", "mediamtx.yml")],
                                      output="screen", respawn=True, respawn_delay=2.0))
    return [
        *actions,
        Node(package="agv_vision", executable="vision", name="vision", namespace=agv_namespace(agv_id),
             parameters=[params], output="screen", respawn=True, respawn_delay=2.0),
    ]


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription([
        DeclareLaunchArgument("agv_id", default_value="1"),
        DeclareLaunchArgument("mock", default_value="false", description="synthetic cameras + simulated detections"),
        DeclareLaunchArgument("mediamtx", default_value="true", description="start the MediaMTX video server"),
        DeclareLaunchArgument("detector", default_value="", description="auto | hailo | cpu | none (default auto)"),
        DeclareLaunchArgument("hailo_model", default_value="", description="HEF path (default /data/models/...)"),
        DeclareLaunchArgument("cameras", default_value="", description="camera names 'front,rear' (default both)"),
        DeclareLaunchArgument("devices", default_value="", description="V4L2 devices, one per camera"),
        DeclareLaunchArgument("width", default_value="", description="capture width (default 1280)"),
        DeclareLaunchArgument("height", default_value="", description="capture height (default 720)"),
        DeclareLaunchArgument("cpu_model", default_value="", description="ONNX path (default /data/models/...)"),
        OpaqueFunction(function=_setup),
    ])
