"""Full AGV stack in /agv_<id>/: robot description, base driver, LiDAR, localization + Nav2.

On the AGV:   ros2 launch agv_bringup agv.launch.py agv_id:=3          (agent + stored map from /data)
Headless sim: ros2 launch agv_bringup agv.launch.py sim:=true nav_mode:=slam
Without the agent (navigation only): ... agent:=false nav_mode:=localization map:=/data/maps/hall.yaml
Test bot (docs/testbot.md): ... robot_type:=testbot  (skid drive on two IBT-2, one USB webcam, manual drive only;
  lidar:=true adds an RPLIDAR: mapping and localization; sim:=true works too)
  autonomy:=true body_length_m:=... body_width_m:=... : slow self-driving and auto mapping (section 9, attended only)
  sim:=true uses the mock Mega + hub motors and sim_scan (2D raycast of worlds/hall.yaml) instead of the RPLIDAR.
"""

import math
import os
import sys

import xacro
from ament_index_python.packages import get_package_share_directory
from launch import LaunchContext, LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

from agv_bringup.tuning import launch_overrides, stored_values
from agv_navigation.params import agv_namespace

TF_REMAPS = [("/tf", "tf"), ("/tf_static", "tf_static")]
URDF_ARGS = ("track_m", "lidar_x_m", "lidar_y_m", "lidar_z_m", "lidar_yaw_rad")
TRUE_FALSE = ("true", "false")
ROBOT_TYPES = ("agv", "testbot")
DEFAULT_TRACK_M = {"agv": "0.40", "testbot": "0.20"}  # TODO(hardware): measure per robot
# Test bot (docs/testbot.md): one USB webcam; 640x480 works on practically every webcam.
TESTBOT_CAMERA = {"cameras": "front", "devices": "/dev/video0", "width": "640", "height": "480", "detector": "none"}
TESTBOT_BODY_M = (0.40, 0.32)  # only used while self-driving is off
TESTBOT_CAPABILITIES = ["skid", "teleop", "vision"]
TESTBOT_LIDAR_CAPABILITIES = ["skid", "teleop", "slam", "vision"]
TESTBOT_AUTO_SPEED_M_S = 0.15  # = velocity_smoother in nav2_testbot.yaml
EXPLORE_MARGIN_M = 0.04  # auto mapping goals: room to turn on the spot + this


def _setup(context: LaunchContext) -> list:
    bringup = get_package_share_directory("agv_bringup")
    base = get_package_share_directory("agv_base_driver")
    nav = get_package_share_directory("agv_navigation")
    agv_id = int(LaunchConfiguration("agv_id").perform(context))
    ns = agv_namespace(agv_id)  # fleet API convention: /agv_07
    sim = LaunchConfiguration("sim").perform(context).lower() == "true"
    gazebo = LaunchConfiguration("gazebo").perform(context).lower() == "true"
    if sim and gazebo:
        raise ValueError("sim:=true (2D LiDAR sim) and gazebo:=true are exclusive")
    robot_type = LaunchConfiguration("robot_type").perform(context)
    if robot_type not in ROBOT_TYPES:
        raise ValueError(f"robot_type must be one of {ROBOT_TYPES}")
    testbot = robot_type == "testbot"
    if testbot and gazebo:
        raise ValueError("robot_type:=testbot has no Gazebo model (use sim:=true)")
    lidar_txt = LaunchConfiguration("lidar").perform(context).lower() or ("false" if testbot else "true")
    if lidar_txt not in TRUE_FALSE:
        raise ValueError("lidar must be true or false (empty = true for agv, false for testbot)")
    lidar = lidar_txt == "true"
    if not lidar and not testbot:
        raise ValueError("lidar:=false is only for robot_type:=testbot: the AGV needs its LiDAR")
    autonomy = LaunchConfiguration("autonomy").perform(context).lower() == "true"
    body_txt = [LaunchConfiguration(k).perform(context) for k in ("body_length_m", "body_width_m")]
    testbot_auto = testbot and autonomy
    if testbot_auto and (not lidar or not all(body_txt)):
        # Keep the robot usable by hand instead of failing the launch.
        print("[agv.launch] SELF-DRIVING STAYS OFF: autonomy:=true needs lidar:=true and the measured body_length_m "
              "and body_width_m (docs/testbot.md section 9)", file=sys.stderr, flush=True)
        testbot_auto = False
    body = [float(v) if v else d for v, d in zip(body_txt, TESTBOT_BODY_M, strict=True)]
    nav_args = {"profile": "testbot", "scan_odometry": str(lidar).lower(),
                "body_length_m": str(body[0]), "body_width_m": str(body[1])} if testbot else {}
    clock = {"use_sim_time": gazebo}  # Gazebo drives /clock; every node of the AGV uses it
    driver_hw: dict[str, object] = {"hardware": "mock"} if sim else {"hardware": "gazebo"} if gazebo else {}
    if sim:  # simulated battery (drains, charges on the world's dock contacts) and sensor errors
        driver_hw["sim_battery_start_pct"] = float(LaunchConfiguration("sim_battery_pct").perform(context))
        driver_hw["sim_encoder_scale"] = float(LaunchConfiguration("sim_encoder_scale").perform(context))
        driver_hw["sim_gyro_bias_rad_s"] = float(LaunchConfiguration("sim_gyro_bias_rad_s").perform(context))
    physical = {k: LaunchConfiguration(k).perform(context) for k in URDF_ARGS}
    # Only an explicit track_m overrides the (per-robot) base driver file.
    track_arg = {"track_m": float(physical["track_m"])} if physical["track_m"] else {}
    physical["track_m"] = physical["track_m"] or DEFAULT_TRACK_M[robot_type]
    # Calibration stored on the AGV (P3.6): overrides the mounting arguments and base driver parameters.
    data_dir = LaunchConfiguration("data_dir").perform(context)
    tuned_urdf, tuned_base = launch_overrides(stored_values(data_dir))
    urdf_args = {**physical, **tuned_urdf}
    robot_description = xacro.process_file(os.path.join(bringup, "urdf", "agv.urdf.xacro"),
                                           mappings=urdf_args).toxml()
    base_params = LaunchConfiguration("base_params").perform(context) or os.path.join(
        base, "config", "base_driver_testbot.yaml" if testbot else "base_driver.yaml")
    start_txt = LaunchConfiguration("start_pose").perform(context)
    start_pose = [float(v) for v in start_txt.split(",")] if start_txt else [0.0]
    if len(start_pose) not in (1, 3):
        raise ValueError("start_pose must be x,y,yaw")
    # sim:=true: the simulated LiDAR sits where the launch arguments say (+ a simulated mounting error); the URDF
    # holds the calibrated belief, so the LiDAR wizard can find the difference.
    laser_pose = [float(physical["lidar_x_m"]), float(physical["lidar_y_m"]),
                  float(physical["lidar_yaw_rad"]) + float(LaunchConfiguration("sim_lidar_yaw_error_rad").perform(
                      context))]

    actions: list = [
        Node(package="robot_state_publisher", executable="robot_state_publisher", namespace=ns,
             parameters=[{"robot_description": robot_description}, clock], remappings=TF_REMAPS, output="screen"),
        Node(package="agv_base_driver", executable="base_driver", name="base_driver", namespace=ns,
             parameters=[base_params, {**driver_hw, **track_arg, **tuned_base}, clock],
             output="screen", respawn=True, respawn_delay=1.0),
    ]
    if gazebo:
        pass  # Gazebo publishes the LiDAR scan (agv_gazebo bridge)
    elif not lidar:
        pass
    elif sim:
        world = LaunchConfiguration("world").perform(context) or os.path.join(bringup, "worlds", "hall.yaml")
        actions.append(Node(package="agv_bringup", executable="sim_scan", name="sim_scan", namespace=ns,
                            output="screen", parameters=[{"world_file": world, "laser_pose": laser_pose,
                                                          "start_pose": start_pose,
                                                          "odom_topic": "sim/truth_odom"}]))
    else:
        actions.append(Node(
            package="rplidar_ros", executable="rplidar_composition", name="rplidar", namespace=ns, output="screen",
            parameters=[{"serial_port": LaunchConfiguration("lidar_port").perform(context),
                         "serial_baudrate": int(LaunchConfiguration("lidar_baud").perform(context)),
                         "frame_id": "laser",
                         "angle_compensate": True,
                         "scan_mode": "Sensitivity"}],
            respawn=True, respawn_delay=2.0))
        # The driver hangs on a dead port after a USB drop: end it so that respawn reconnects.
        actions.append(Node(package="agv_bringup", executable="lidar_guard", name="lidar_guard", namespace=ns,
                            output="screen", respawn=True, respawn_delay=2.0))
    if LaunchConfiguration("vision").perform(context).lower() == "true":
        vision = get_package_share_directory("agv_vision")
        actions.append(IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(vision, "launch", "vision.launch.py")),
            launch_arguments={"agv_id": str(agv_id), "mock": str(sim or gazebo).lower(),
                              "mediamtx": LaunchConfiguration("mediamtx").perform(context),
                              **(TESTBOT_CAMERA if testbot else {})}.items()))
    nav_mode = LaunchConfiguration("nav_mode").perform(context)
    if not lidar:
        nav_mode = "odom_only"  # no SLAM or localization; odometry (EKF) for the pose only
    testbot_agent: dict[str, object] = {
        "lidar_fitted": lidar, "autonomy": testbot_auto, "scan_odometry": lidar,
        "auto_max_speed_m_s": TESTBOT_AUTO_SPEED_M_S,
        "explore_clearance_m": math.hypot(*body) / 2 + EXPLORE_MARGIN_M,
        "nav_args": [f"{k}:={v}" for k, v in nav_args.items()],
        "capabilities": [*(TESTBOT_LIDAR_CAPABILITIES if lidar else TESTBOT_CAPABILITIES),
                         *(["nav2", "collision_monitor"] if testbot_auto else [])],
        "cameras": [TESTBOT_CAMERA["cameras"]],
        "camera_width": int(TESTBOT_CAMERA["width"]), "camera_height": int(TESTBOT_CAMERA["height"]),
        "auto_charge": False} if testbot else {}
    if LaunchConfiguration("agent").perform(context).lower() == "true":
        # The agent runs the navigation stack itself (switches slam <-> localization for the PC).
        csv = [e.strip() for e in LaunchConfiguration("zenoh_listen").perform(context).split(",") if e.strip()]
        connect = [e.strip() for e in LaunchConfiguration("zenoh_connect").perform(context).split(",") if e.strip()]
        actions.append(Node(
            package="agv_agent", executable="agv_agent", name="agv_agent", namespace=ns, output="screen",
            remappings=TF_REMAPS,
            parameters=[{"agv_id": agv_id, "data_dir": data_dir,
                         "simulated": sim or gazebo,
                         "initial_nav_mode": "auto" if nav_mode == "localization" else nav_mode,
                         "zenoh_listen": csv or [""], "zenoh_connect": connect or [""],
                         "zenoh_multicast": LaunchConfiguration("zenoh_multicast").perform(context).lower() == "true",
                         "video_host": LaunchConfiguration("video_host").perform(context),
                         "traffic_mode": "solo" if testbot else LaunchConfiguration("traffic_mode").perform(context),
                         "roster": [int(i) for i in LaunchConfiguration("roster").perform(context).split(",")
                                    if i.strip()] or [0],
                         **testbot_agent},
                        clock],
            respawn=True, respawn_delay=2.0))
        return actions
    actions.append(IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(nav, "launch", "navigation.launch.py")),
        launch_arguments={"agv_id": str(agv_id), "mode": "localization" if nav_mode == "auto" else nav_mode,
                          "map": LaunchConfiguration("map").perform(context),
                          "nav2": str(not testbot or testbot_auto).lower(), **nav_args,
                          "use_sim_time": str(gazebo).lower()}.items()))
    return actions


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription([
        DeclareLaunchArgument("agv_id", default_value="1", description="AGV number; namespace /agv_<2-digit id>"),
        DeclareLaunchArgument("robot_type", default_value="agv",
                              description="agv (swerve AGV) | testbot (skid-steer test bot, docs/testbot.md)"),
        DeclareLaunchArgument("sim", default_value="false", description="mock hardware + simulated LiDAR (2D)"),
        DeclareLaunchArgument("gazebo", default_value="false",
                              description="hardware in Gazebo (use agv_gazebo/gazebo.launch.py, which sets this)"),
        DeclareLaunchArgument("world", default_value="", description="sim world YAML (default worlds/hall.yaml)"),
        DeclareLaunchArgument("start_pose", default_value="",
                              description="sim:=true start pose in the world 'x,y,yaw' (default: the world's)"),
        DeclareLaunchArgument("agent", default_value="true",
                              description="start agv_agent (fleet API bridge); it then supervises navigation"),
        DeclareLaunchArgument("nav_mode", default_value="auto",
                              description="auto (stored map, else odom_only) | slam | localization | odom_only"),
        DeclareLaunchArgument("map", default_value="", description="map YAML (agent:=false, localization only)"),
        DeclareLaunchArgument("data_dir", default_value="/data", description="agent's persistent data"),
        DeclareLaunchArgument("zenoh_listen", default_value="", description="fleet API endpoints, comma separated"),
        DeclareLaunchArgument("zenoh_connect", default_value="", description="fleet API peers to connect to"),
        DeclareLaunchArgument("zenoh_multicast", default_value="true", description="multicast scouting"),
        DeclareLaunchArgument("traffic_mode", default_value="peer",
                              description="peer = zone locks with the other AGVs (agv_traffic) | "
                                          "solo = the only AGV on the site"),
        DeclareLaunchArgument("sim_battery_pct", default_value="80.0",
                              description="sim:=true: start charge of the simulated battery (%)"),
        DeclareLaunchArgument("sim_encoder_scale", default_value="1.0",
                              description="sim:=true: wheel encoder error (odometry wizard test), 1.0 = none"),
        DeclareLaunchArgument("sim_gyro_bias_rad_s", default_value="0.0",
                              description="sim:=true: gyro z bias (IMU wizard test)"),
        DeclareLaunchArgument("sim_lidar_yaw_error_rad", default_value="0.0",
                              description="sim:=true: LiDAR mounting yaw error (LiDAR wizard test)"),
        DeclareLaunchArgument("roster", default_value="",
                              description="site roster 'id,id,...' until the PC publishes one (simulation)"),
        DeclareLaunchArgument("vision", default_value="true", description="cameras + detection + video (agv_vision)"),
        DeclareLaunchArgument("mediamtx", default_value="true",
                              description="start MediaMTX (false when another AGV in the same sim container runs it)"),
        DeclareLaunchArgument("video_host", default_value="",
                              description="host in WHEP URLs (default: the AGV's IP; 127.0.0.1 for Docker sims)"),
        DeclareLaunchArgument("base_params", default_value="", description="base driver params file (per robot)"),
        DeclareLaunchArgument("lidar", default_value="",
                              description="true | false: RPLIDAR fitted (empty = true for agv, false for testbot)"),
        DeclareLaunchArgument("autonomy", default_value="false",
                              description="robot_type:=testbot: true = self-driving and auto mapping (attended only)"),
        DeclareLaunchArgument("body_length_m", default_value="",
                              description="testbot: measured outer length (x); needed for autonomy:=true"),
        DeclareLaunchArgument("body_width_m", default_value="", description="testbot: measured outer width (y)"),
        DeclareLaunchArgument("lidar_baud", default_value="256000", description="A2M12: 256000, A2M8: 115200"),
        DeclareLaunchArgument("lidar_port", default_value="/dev/agv_lidar", description="udev symlink (deploy/pi)"),
        # Mounting. TODO(hardware): measure per robot; track_m must match the base driver.
        DeclareLaunchArgument("track_m", default_value="",
                              description="empty = the base driver file's value"),
        DeclareLaunchArgument("lidar_x_m", default_value="0.0"),
        DeclareLaunchArgument("lidar_y_m", default_value="0.0"),
        DeclareLaunchArgument("lidar_z_m", default_value="0.32"),
        DeclareLaunchArgument("lidar_yaw_rad", default_value="3.14159265"),
        OpaqueFunction(function=_setup),
    ])
