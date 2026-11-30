"""Simulated RPLIDAR for headless tests (`agv.launch.py sim:=true`): raycasts a 2D world from the mock base's
ground truth (`odom_topic`, the mock base driver's `sim/truth_odom`) and publishes `scan` in the `laser` frame:
world pose = start_pose (+) truth pose. With `odom` it raycasts from the base driver's odometry instead.
"""

from __future__ import annotations

import math

import numpy as np
import rclpy
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Bool

from .world2d import World, compose, raycast


class SimScan(Node):
    def __init__(self) -> None:
        super().__init__("sim_scan")
        world_file = str(self.declare_parameter("world_file", "").value)
        self.rate_hz = float(self.declare_parameter("rate_hz", 10.0).value)
        self.beams = int(self.declare_parameter("beams", 720).value)
        self.min_range = float(self.declare_parameter("range_min_m", 0.2).value)
        self.max_range = float(self.declare_parameter("range_max_m", 12.0).value)
        self.noise = float(self.declare_parameter("noise_std_m", 0.01).value)
        mount = list(self.declare_parameter("laser_pose", [0.0, 0.0, math.pi]).value)  # x, y, yaw in base_link
        self.frame = str(self.declare_parameter("frame_id", "laser").value)
        if not world_file:
            raise ValueError("world_file is required")
        if not (1.0 <= self.rate_hz <= 40.0 and 36 <= self.beams <= 4000 and 0 < self.min_range < self.max_range):
            raise ValueError("invalid sim_scan parameters")
        self.world = World.load(world_file)
        start = list(self.declare_parameter("start_pose", [0.0]).value)  # [x, y, yaw]; [0.0] = the world's
        if len(start) == 3:
            self.world = World(self.world.name, (float(start[0]), float(start[1]), float(start[2])),
                               self.world.segments, self.world.docks, self.world.contact_tolerance_m)
        self.mount = (float(mount[0]), float(mount[1]), float(mount[2]))
        self.odom = (0.0, 0.0, 0.0)
        self.rng = np.random.default_rng(1)
        self.angles = np.linspace(-math.pi, math.pi, self.beams, endpoint=False)
        self.pub = self.create_publisher(LaserScan, "scan", qos_profile_sensor_data)
        # Charging contacts of the world's docks (read by the mock base driver's simulated battery).
        self.pub_contact = self.create_publisher(Bool, "sim/dock_contact", 10)
        self.create_subscription(Odometry, str(self.declare_parameter("odom_topic", "odom").value), self._on_odom, 10)
        self.create_timer(1.0 / self.rate_hz, self._tick)
        self.get_logger().info(f"sim_scan: world '{self.world.name}' with {len(self.world.segments)} segments")

    def _on_odom(self, msg: Odometry) -> None:
        q = msg.pose.pose.orientation
        yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        self.odom = (msg.pose.pose.position.x, msg.pose.pose.position.y, yaw)

    def _tick(self) -> None:
        base = compose(self.world.start_pose, self.odom)
        self.pub_contact.publish(Bool(data=self.world.dock_contact(*base) >= 0))
        lx, ly, lyaw = compose(base, self.mount)
        ranges = raycast(self.world, lx, ly, self.angles + lyaw, self.max_range)
        finite = np.isfinite(ranges)
        ranges[finite] += self.rng.normal(0.0, self.noise, int(finite.sum()))
        ranges[finite & (ranges < self.min_range)] = np.inf
        msg = LaserScan()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = self.frame
        msg.angle_min = -math.pi
        msg.angle_increment = 2.0 * math.pi / self.beams
        msg.angle_max = msg.angle_min + msg.angle_increment * (self.beams - 1)
        msg.scan_time = 1.0 / self.rate_hz
        msg.time_increment = msg.scan_time / self.beams
        msg.range_min = self.min_range
        msg.range_max = self.max_range
        msg.ranges = ranges.astype(np.float32).tolist()
        self.pub.publish(msg)


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = SimScan()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
