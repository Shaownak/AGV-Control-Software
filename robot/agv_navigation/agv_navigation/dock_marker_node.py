"""ROS 2 node `dock_marker`: LiDAR dock marker detection for the Nav2 docking server.

Subscribes `scan` (sensor_msgs/LaserScan), uses TF base_link <- scan frame (the search looks ahead of the base),
publishes `detected_dock_pose` (geometry_msgs/PoseStamped, scan frame)
whenever a free-standing plate of the marker width is seen ahead (see dock_marker.py). The docking server
(opennav_docking SimpleChargingDock, `use_external_detection_pose: true`) refines and filters it.
Parameters: marker_width_m, width_tolerance_m, max_rms_m, search_range_m, search_half_angle_rad, cluster_gap_m,
clearance_m, min_points (defaults in MarkerParams).
"""

from __future__ import annotations

import math
from dataclasses import asdict
from typing import Any

import numpy as np
import rclpy
from geometry_msgs.msg import PoseStamped
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from tf2_ros import Buffer, TransformException, TransformListener

from .dock_marker import MarkerParams, detect, scan_points


class DockMarkerNode(Node):
    def __init__(self) -> None:
        super().__init__("dock_marker")
        defaults = asdict(MarkerParams())
        self.p = MarkerParams(**{k: type(v)(self.declare_parameter(k, v).value) for k, v in defaults.items()})
        self.base_frame = str(self.declare_parameter("base_frame", "base_link").value)
        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self._forward: float | None = None  # base_link x axis in the scan frame
        self.pub = self.create_publisher(PoseStamped, "detected_dock_pose", 10)
        self.create_subscription(LaserScan, "scan", self._on_scan, qos_profile_sensor_data)

    def _forward_rad(self, frame: str) -> float | None:
        if self._forward is None:
            try:
                q = self.tf_buffer.lookup_transform(frame, self.base_frame, Time()).transform.rotation
            except TransformException:
                return None
            self._forward = math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        return self._forward

    def _on_scan(self, msg: Any) -> None:
        forward = self._forward_rad(msg.header.frame_id)
        if forward is None:
            return  # mounting unknown yet (TF)
        pts = scan_points(np.asarray(msg.ranges, dtype=np.float64), msg.angle_min, msg.angle_increment,
                          msg.range_max)
        m = detect(pts, self.p, forward)
        if m is None:
            return
        out = PoseStamped()
        out.header = msg.header
        out.pose.position.x, out.pose.position.y = m.x, m.y
        out.pose.orientation.z, out.pose.orientation.w = math.sin(m.yaw / 2), math.cos(m.yaw / 2)
        self.pub.publish(out)


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = DockMarkerNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
