"""Launch the base driver in the AGV namespace: ros2 launch agv_base_driver base_driver.launch.py agv_id:=3"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration, PythonExpression
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description() -> LaunchDescription:
    default_params = os.path.join(get_package_share_directory("agv_base_driver"), "config", "base_driver.yaml")
    agv_id = LaunchConfiguration("agv_id")
    mock = LaunchConfiguration("use_mock_hardware")
    return LaunchDescription([
        DeclareLaunchArgument("agv_id", default_value="1", description="AGV number (namespace /agv_<2-digit id>)"),
        DeclareLaunchArgument("params_file", default_value=default_params),
        DeclareLaunchArgument("use_mock_hardware", default_value="true",
                              description="Simulated Mega and hub motors (TODO(hardware): false on the AGV)"),
        Node(
            package="agv_base_driver",
            executable="base_driver",
            name="base_driver",
            namespace=PythonExpression(["'agv_%02d' % int('", agv_id, "')"]),  # fleet API: /agv_07
            parameters=[LaunchConfiguration("params_file"),
                        {"use_mock_hardware": ParameterValue(mock, value_type=bool)}],
            output="screen",
            respawn=True,
            respawn_delay=1.0,
        ),
    ])
